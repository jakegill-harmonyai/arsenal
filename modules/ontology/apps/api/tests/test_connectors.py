"""Reader checks run without a PostgreSQL ledger."""

import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from ontology.connectors import FileConnection, SourceError, SQLConnection, _engine, consistent_read, describe, read


@pytest.mark.parametrize("connector, driver", [("postgresql", "psycopg"), ("mssql", "pymssql"), ("mysql", "pymysql")])
def test_sql_driver_selection(monkeypatch, connector, driver):
    monkeypatch.setenv("PLANT_URL", f"{connector}://reader@localhost/erp")
    engine = _engine(SQLConnection(connector=connector, url_env="PLANT_URL", resources={"items": "items"}))
    try:
        assert engine.dialect.driver == driver
    finally:
        engine.dispose()


@pytest.mark.parametrize("connector, isolation", [("mssql", "SNAPSHOT"), ("mysql", "REPEATABLE READ")])
def test_group_refuses_weaker_sql_reads(monkeypatch, connector, isolation):
    config = SQLConnection(connector=connector, url_env="PLANT_URL", resources={"orders": "orders", "lots": "lots"})
    engine = MagicMock()
    monkeypatch.setattr("ontology.connectors._engine", lambda _: engine)
    session = engine.connect.return_value.__enter__.return_value
    if connector == "mysql":
        session.scalar.side_effect = ["InnoDB", "MyISAM"]
        error = SourceError
    else:
        session.execution_options.side_effect = OperationalError("snapshot unavailable", {}, Exception())
        error = OperationalError
    with pytest.raises(error), consistent_read(config, list(config.resources)):
        pytest.fail("An unavailable snapshot must stop the whole extraction")
    session.execution_options.assert_called_once_with(isolation_level=isolation)
    engine.dispose.assert_called_once()


def test_sql_batches_and_read_only_file(tmp_path, monkeypatch):
    path = tmp_path / "plant.db"
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE "Order" (id INTEGER, name TEXT)')
        db.executemany('INSERT INTO "Order" VALUES (?, ?)', [(i, "Gear") for i in range(9000)])
    monkeypatch.setenv("PLANT_URL", f"sqlite:///{path}")
    config = SQLConnection(connector="sqlite", url_env="PLANT_URL", resources={"orders": "Order"})
    assert set(describe(config, "orders")) == {"id", "name"}
    with read(config, "orders") as reader:
        chunks = list(reader)
        assert len(chunks) > 1 and sum(batch.num_rows for batch in chunks) == 9000
    with _engine(config).connect() as db, pytest.raises(OperationalError, match="readonly"):
        db.execute(text('DELETE FROM "Order"'))


def test_missing_or_wrong_connection(monkeypatch, tmp_path):
    config = SQLConnection(connector="sqlite", url_env="PLANT_URL", resources={"orders": "orders"})
    monkeypatch.delenv("PLANT_URL", raising=False)
    with pytest.raises(SourceError, match="not configured"):
        describe(config, "orders")
    monkeypatch.setenv("PLANT_URL", "mysql://example/erp")
    with pytest.raises(SourceError, match="does not match"):
        describe(config, "orders")
    path = tmp_path / "missing.db"
    monkeypatch.setenv("PLANT_URL", f"sqlite:///{path}")
    with pytest.raises(SourceError, match="missing"):
        describe(config, "orders")
    assert not path.exists()


def test_files_by_declared_format(tmp_path: Path):
    config = FileConnection(connector="files", resources={"lots": {"format": "csv"}, "orders": {"format": "parquet"}})
    csv = tmp_path / "abc123"
    csv.write_text("id,done\nL1,true\n")
    with read(config, "lots", csv) as data:
        assert data.read_all().to_pylist() == [{"id": "L1", "done": True}]
    parquet = tmp_path / "other"
    table = pa.table({"id": ["L2"], "done": [False]})
    pq.write_table(table, parquet)
    with read(config, "orders", parquet) as data:
        assert data.read_all().equals(table)
    with pytest.raises(ValidationError):
        FileConnection(connector="files", resources={"lots": {"format": "csv", "sheet": "Sheet1"}})


def test_csv_instants_are_portable_across_worker_timezones(tmp_path):
    path = tmp_path / "checks"
    path.write_text("measured_at,local_time\n2026-01-05T07:30:00-05:00,2026-01-05T07:30:00\n")
    config = FileConnection(connector="files", resources={"checks": {"format": "csv"}})
    with read(config, "checks", path) as reader:
        table = reader.read_all()
    assert table.schema.field("measured_at").type == pa.timestamp("us", tz="UTC")
    assert table["measured_at"][0].as_py().isoformat() == "2026-01-05T12:30:00+00:00"
    assert table["local_time"][0].as_py().isoformat() == "2026-01-05T07:30:00"
