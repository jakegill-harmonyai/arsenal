'''Execute the same mapping against pinned snapshots in DuckDB or Spark.'''

import os
from contextlib import contextmanager
from typing import Protocol

import duckdb
from pyiceberg.catalog import Catalog

from .iceberg import resolve
from .model import DuckDB, Snapshot, Spark
from .relational import DISTRIBUTED_SQL, LOCAL_SQL, SQLDialect


def can_resubmit(engine: str) -> bool:
    """Only an in-process attempt has a known lifetime after losing its claim."""
    return engine == "duckdb"


class Engine(Protocol):
    version: str
    dialect: SQLDialect

    def scan(self, name: str, ref: Snapshot, columns: list[str]) -> None: ...
    def view(self, name: str, query: str) -> None: ...
    def first(self, query: str) -> tuple | None: ...
    def write(self, name: str, target: str) -> None: ...


class Local:
    dialect = LOCAL_SQL
    version = duckdb.__version__

    def __init__(self, catalog: Catalog, db: duckdb.DuckDBPyConnection):
        self.catalog = catalog
        self.db = db

    def scan(self, name, ref, columns):
        '''Repeated local checks read the same projected rows.'''
        source = resolve(self.catalog, ref)
        reader = source.scan(snapshot_id=ref.snapshot_id, selected_fields=tuple(columns)).to_arrow_batch_reader()
        self.db.register("_batches", reader)
        try:
            self.db.execute(f'CREATE TEMP TABLE "{name}" AS SELECT * FROM _batches')
        finally:
            self.db.unregister("_batches")

    def view(self, name, query):
        self.db.execute(f'CREATE TEMP VIEW "{name}" AS {query}')

    def first(self, query):
        return self.db.execute(query).fetchone()

    def write(self, name, target):
        '''Each local candidate gets its own Iceberg table.'''
        reader = self.db.sql(f'SELECT * FROM "{name}"').to_arrow_reader()
        table = self.catalog.create_table(target, schema=reader.schema, properties={"format-version": "2"})
        table.append(reader)


class Distributed:
    dialect = DISTRIBUTED_SQL

    def __init__(self, session, catalog_name: str):
        self.session = session
        self.prefix = f"`{catalog_name}`"
        self.version = session.version

    def qualified(self, name: str) -> str:
        '''Spark must resolve tables in the configured Iceberg catalog.'''
        namespace, table = name.split(".")
        return f"{self.prefix}.`{namespace}`.`{table}`"

    def scan(self, name, ref, columns):
        '''Spark reads the pinned version directly from Iceberg.'''
        fields = ", ".join(f"`{c}`" for c in columns)
        query = f"SELECT {fields} FROM {self.qualified(ref.table)} VERSION AS OF {ref.snapshot_id}"
        self.session.sql(query).createOrReplaceTempView(name)

    def view(self, name, query):
        self.session.sql(query).createOrReplaceTempView(name)

    def first(self, query):
        row = self.session.sql(query).first()
        return tuple(row) if row is not None else None

    def write(self, name, target):
        '''Distributed results stay in Iceberg without passing through the client.'''
        self.session.table(name).writeTo(self.qualified(target)).using("iceberg").tableProperty(
            "format-version", "2"
        ).create()


@contextmanager
def connect(config: DuckDB | Spark, catalog: Catalog):
    '''Both engines interpret timestamps in UTC.'''
    if isinstance(config, DuckDB):
        with duckdb.connect(config={"threads": config.threads}) as db:
            db.execute("SET TimeZone = 'UTC'")
            yield Local(catalog, db)
    else:
        endpoint = os.getenv(config.endpoint_env)
        if not endpoint:
            raise ValueError(f"missing Spark Connect endpoint in {config.endpoint_env}")
        try:
            from pyspark.sql import SparkSession
        except ImportError as exc:
            raise ValueError("Spark requires uv sync --extra spark") from exc
        session = SparkSession.builder.remote(endpoint).create()
        try:
            session.conf.set("spark.sql.session.timeZone", "UTC")
            session.conf.set("spark.sql.caseSensitive", "true")
            yield Distributed(session, config.catalog)
        finally:
            session.stop()
