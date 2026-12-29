'''Execute the same mapping against pinned snapshots in DuckDB, Spark or a pipeline's own image.'''

import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import duckdb
import pyarrow as pa
from pyiceberg.catalog import Catalog

from . import container
from .iceberg import resolve
from .model import DuckDB, Python, Run, Runtime, Snapshot
from .relational import DISTRIBUTED_SQL, LOCAL_SQL, SQLDialect


def can_resubmit(engine: str) -> bool:
    """Only an in-process attempt has a known lifetime after losing its claim."""
    # A container reads staged files and reaches nothing else, so running it again is safe.
    return engine in ("duckdb", "python")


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


class Container(Local):
    """DuckDB maps and checks the inputs and the result. The image does the work between them."""

    def __init__(self, catalog: Catalog, db: duckdb.DuckDBPyConnection, config: Python, ask: container.Ask | None):
        super().__init__(catalog, db)
        self.config = config
        self.ask = ask

    def transform(self, run: Run, name: str) -> None:
        """Hand over each mapped input as one Arrow file and read one back. Input names never become paths unchecked."""
        with TemporaryDirectory() as folder:
            inputs = Path(folder).resolve() / "inputs"
            outputs = inputs.with_name("outputs")
            inputs.mkdir()
            outputs.mkdir()
            present = [key for key in run.pipeline.inputs if key in run.binding.sources]
            for key in present:
                reader = self.db.sql(f'SELECT * FROM "{key}"').to_arrow_reader()
                with pa.ipc.new_file(str(inputs / f"{key}.arrow"), reader.schema) as writer:
                    for batch in reader:
                        writer.write_batch(batch)
            request = {"parameters": run.parameters, "absent": sorted(run.pipeline.inputs.keys() - set(present))}
            (inputs / "request.json").write_text(json.dumps(request))
            report = container.execute(run.pipeline.query, run.pipeline.name, run.id, self.config, inputs, outputs, self.ask)
            path = outputs / "result.arrow"
            if path.is_symlink() or not path.is_file():
                raise ValueError("The image did not return a result")
            if report.rows.keys() != {step.id for step in run.pipeline.query.steps}:
                raise ValueError("The image ran other steps than its definition declares")
            with pa.memory_map(str(path)) as source:
                self.db.register("_batches", pa.ipc.open_file(source).read_all())
                try:
                    self.db.execute(f'CREATE TEMP TABLE "{name}" AS SELECT * FROM _batches')
                finally:
                    self.db.unregister("_batches")
        self.version = report.engine
        run.rows, run.samples = report.rows, report.samples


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
        fields = ", ".join(map(self.dialect.quote, columns))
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
def connect(config: Runtime, catalog: Catalog, ask: container.Ask | None = None):
    '''Every engine interprets timestamps in UTC.'''
    if isinstance(config, (DuckDB, Python)):
        threads = config.threads if isinstance(config, DuckDB) else config.cpus
        with duckdb.connect(config={"threads": threads}) as db:
            db.execute("SET TimeZone = 'UTC'")
            yield Local(catalog, db) if isinstance(config, DuckDB) else Container(catalog, db, config, ask)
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
