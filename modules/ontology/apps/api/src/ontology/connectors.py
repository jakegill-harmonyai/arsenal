"""Read approved database relations and delivered files as Arrow batches."""

import csv
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from itertools import chain
from pathlib import Path
from typing import Annotated, Any, Literal
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import Field, model_validator
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection as SQLSession
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from .model import ColumnName, Model, Name

os.environ.setdefault("RUNTIME__DLTHUB_TELEMETRY", "false")

DRIVERS = {"postgresql": "postgresql+psycopg", "mysql": "mysql+pymysql", "mssql": "mssql+pymssql", "sqlite": "sqlite+pysqlite"}
BATCH_SIZE = 8192
MAX_UPLOAD = 32 * 1024 * 1024
FileFormat = Literal["csv", "parquet", "xlsx"]


class SourceError(Exception):
    """A diagnostic safe to return without connection strings or record values."""


class SQLProfile(Model):
    """An operator explicitly permits discovery of this entire schema."""

    connector: Literal["postgresql", "mssql"]
    url_env: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
    schema_name: str = Field(min_length=1)


class SQLConnection(Model):
    connector: Literal["postgresql", "mysql", "mssql", "sqlite"]
    url_env: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
    schema_name: str | None = None
    resources: dict[Name, Annotated[str, Field(min_length=1)]] = Field(min_length=1)


class FileResource(Model):
    format: FileFormat
    sheet: str | None = None

    @model_validator(mode="after")
    def validate_sheet(self):
        if self.sheet is not None and (not self.sheet or self.format != "xlsx"):
            raise ValueError("Only Excel resources can specify a worksheet")
        return self


class FileConnection(Model):
    connector: Literal["files"]
    resources: dict[Name, FileResource] = Field(min_length=1)


Connection = Annotated[SQLConnection | FileConnection, Field(discriminator="connector")]


class Since(Model):
    """Leave out rows dated before this day, such as years an application never uses."""

    column: ColumnName
    day: Annotated[date, Field(strict=False)]


@dataclass(frozen=True)
class Selection:
    """The part of a relation one extraction reads."""

    since: Since | None = None
    cursor: str | None = None
    after: Any = None

    @property
    def columns(self) -> set[str]:
        return {name for name in (self.cursor, self.since and self.since.column) if name}

    def __call__(self, query, table, *_):
        if self.since:
            column = table.columns[self.since.column]
            # SQLite accepts only a full timestamp for a timestamp column.
            query = query.where(column >= (datetime.combine(self.since.day, time()) if column.type.python_type is datetime else self.since.day))
        return query if self.after is None else query.where(table.columns[self.cursor] > self.after)


def _engine(config: SQLConnection | SQLProfile):
    value = os.getenv(config.url_env)
    if not value:
        raise SourceError("Source URL is not configured")
    url = make_url(value)
    if url.get_backend_name() != config.connector:
        raise SourceError("Source URL does not match the installed connector")
    if config.connector == "sqlite":
        if not url.database or not Path(url.database).is_file():
            raise SourceError("SQLite source file is missing")
        url = url.set(database=Path(url.database).resolve().as_uri(), query={"uri": "true", "mode": "ro"})
    return create_engine(url.set(drivername=DRIVERS[config.connector]), poolclass=NullPool, hide_parameters=True)


def discover(config: SQLProfile) -> list[str]:
    engine = _engine(config)
    try:
        db = inspect(engine)
        return sorted(set(db.get_table_names(schema=config.schema_name)) | set(db.get_view_names(schema=config.schema_name)))
    finally:
        engine.dispose()


@contextmanager
def consistent_read(config: SQLConnection, resources: list[str]) -> Iterator[SQLSession]:
    """All data cursors in this export share the same physical connection and transaction."""
    engine = _engine(config)
    try:
        with engine.connect() as connection:
            if config.connector == "sqlite":
                # The sqlite driver otherwise defers BEGIN past SELECTs.
                connection.exec_driver_sql("BEGIN")
            else:
                isolation = "SNAPSHOT" if config.connector == "mssql" else "REPEATABLE READ"
                connection.execution_options(isolation_level=isolation)
                connection.begin()
            if config.connector == "mysql":
                storage = text("SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA = COALESCE(:db, DATABASE()) AND TABLE_NAME = :name")
                for resource in resources:
                    if connection.scalar(storage, {"db": config.schema_name, "name": config.resources[resource]}) != "InnoDB":
                        raise SourceError("A consistent MySQL group requires InnoDB base tables")
            yield connection
            # Closing rolls back this read-only transaction.
    finally:
        engine.dispose()


@contextmanager
def _relation(config: SQLConnection, resource: str, session: SQLSession | None = None, selection: Selection | None = None):
    from dlt.sources.sql_database import TableLoader, sql_table

    class SnapshotLoader(TableLoader):
        # Keep dlt's projection and Arrow conversion, but share the export's open transaction.
        def _load_rows(self, query, backend_kwargs):
            with session.execute(query.execution_options(yield_per=self.chunk_size)) as result:
                yield from self._convert_result(result, backend_kwargs)

    engine = _engine(config)
    try:
        yield sql_table(
            credentials=engine,
            table_loader_class=SnapshotLoader if session is not None else None,
            table=config.resources[resource],
            schema=config.schema_name,
            backend="pyarrow",
            reflection_level="full_with_precision",
            chunk_size=BATCH_SIZE,
            query_adapter_callback=selection,
        )
    finally:
        engine.dispose()


def describe(config: SQLConnection, resource: str) -> dict[str, str]:
    """Reflect only relations approved by the installation."""
    with _relation(config, resource) as table:
        return {key: column.get("data_type", "unknown") for key, column in table.columns.items()}


def _batches(items) -> Iterator[pa.RecordBatch]:
    for item in items:
        if isinstance(item, pa.Table):
            yield from item.to_batches()
        else:
            yield item


def _reader(items, empty_schema=None) -> pa.RecordBatchReader:
    batches = _batches(items)
    first = next(batches, None)
    if first is None:
        if empty_schema is None:
            raise SourceError("No rows found. Use a typed Parquet file to replace a dataset with zero rows")
        return pa.RecordBatchReader.from_batches(empty_schema(), [])
    return pa.RecordBatchReader.from_batches(first.schema, chain([first], batches))


def _excel(path: Path, sheet: str | None) -> pa.Table:
    from openpyxl import load_workbook

    with ZipFile(path) as archive:
        if sum(item.file_size for item in archive.infolist()) > 128 * 1024 * 1024:
            raise SourceError("Excel workbook exceeds the expanded size limit")
    with path.open("rb") as stream:
        workbook = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            tab = workbook[sheet] if sheet else workbook.worksheets[0]
            if tab.max_column and tab.max_row and tab.max_column * tab.max_row > 1_000_000:
                raise SourceError("Excel worksheet exceeds one million cells")
            rows = tab.iter_rows(values_only=True)
            header = next(rows, ())
            if not header or any(not isinstance(key, str) or not key.strip() for key in header) or len(set(header)) != len(header):
                raise SourceError("Excel requires distinct, non-empty text headers")
            columns = {name: [] for name in header}
            for number, row in enumerate(rows, 2):
                if number * len(header) > 1_000_000 or len(row) != len(header):
                    raise SourceError("Invalid Excel row width or worksheet size")
                for name, value in zip(header, row, strict=True):
                    columns[name].append(value)
            return pa.table(columns)
        finally:
            workbook.close()


@contextmanager
def read(
    config: SQLConnection | FileConnection,
    resource: str,
    path: Path | None = None,
    *,
    session: SQLSession | None = None,
    selection: Selection | None = None,
) -> Iterator[pa.RecordBatchReader]:
    """Keep the underlying cursor or file open until the Iceberg writer finishes."""
    if isinstance(config, SQLConnection):
        from dlt.common.libs.pyarrow import columns_to_arrow

        with _relation(config, resource, session, selection) as table:
            if selection and (unknown := selection.columns - table.columns.keys()):
                raise SourceError(f"Unknown source columns {sorted(unknown)}")

            def empty_schema():
                schema = columns_to_arrow(table.columns, None, "UTC")
                if len(schema) != len(table.columns):
                    raise SourceError("Cannot infer all column types for an empty SQL relation")
                return schema

            with _reader(table, empty_schema) as reader:
                yield reader
        return
    if path is None or not path.is_file():
        raise SourceError("File delivery is missing")
    selection = config.resources[resource]
    if selection.format == "xlsx":
        yield _excel(path, selection.sheet).to_reader(max_chunksize=BATCH_SIZE)
        return

    from dlt.sources.filesystem import filesystem, read_csv_duckdb, read_parquet

    files = filesystem(bucket_url=path.resolve().parent.as_uri(), file_glob=path.name)
    if selection.format == "parquet":
        data = files | read_parquet(use_pyarrow=True, chunksize=BATCH_SIZE)
        with _reader(data, lambda: pq.read_schema(path)) as reader:
            yield reader
    else:
        with path.open(encoding="utf-8-sig", newline="") as file:
            header = next(csv.reader(file), [])
        data = files | read_csv_duckdb(use_pyarrow=True, chunk_size=BATCH_SIZE, header=True, delimiter=",", sample_size=-1)
        with _reader(data) as reader:
            if reader.schema.names != header:
                raise SourceError("CSV requires distinct, non-empty headers")
            # DuckDB labels instants with the host zone. Iceberg expects UTC and Arrow preserves the epoch on cast.
            schema = reader.schema
            for index, field in enumerate(schema):
                if pa.types.is_timestamp(field.type) and field.type.tz and field.type.tz != "UTC":
                    schema = schema.set(index, field.with_type(pa.timestamp(field.type.unit, tz="UTC")))
            yield reader.cast(schema) if schema != reader.schema else reader
