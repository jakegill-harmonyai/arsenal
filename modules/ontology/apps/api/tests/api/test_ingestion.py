"""Exercise the public ingestion interface against a disposable ledger and real Iceberg tables."""

import io
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from openpyxl import Workbook
from sqlalchemy import func, text, update

from ontology.connectors import SQLConnection
from src.lib.db.installation import check_worker_schema, prepare_ledger
from src.lib.db.session import get_engine
from src.models.ontology.model import OntologySyncRun
from src.schemas.ontology.catalog import Registry
from src.services.ontology.ingestion import worker
from src.worker import run_once

ROOT = "/ontology"
SYNCS = f"{ROOT}/syncs"
RUNS = f"{ROOT}/sync-runs"
SOURCE = f"{ROOT}/sources/raw.delivery"
CSV = b"id,check_id,is_open\nwo101,c1,true\nwo102,c2,false\n"


@pytest.fixture
def sources(installation):
    registry = Path(__file__).resolve().parents[2] / "examples" / "registry.connectors.yaml"
    installation.connections = Registry.model_validate(yaml.safe_load(registry.read_text())).connections
    return installation


def register(client, resource="inspections", connection="uploads", **options):
    body = dict(name="orders", connection=connection, resource=resource, destination="raw.delivery", **options)
    response = client.post(SYNCS, json=body)
    assert response.status_code == 201, response.text
    return body


def upload(client, content=CSV, token=None, **params):
    return client.post(
        f"{SYNCS}/orders/uploads",
        params={"request_id": str(token or uuid4()), **params},
        content=content,
        headers={"content-type": "application/octet-stream"},
    )


def submit_sql(client, token=None):
    return client.post(f"{SYNCS}/orders/runs", json={"request_id": str(token or uuid4())})


def finish(client, installation, response, status="succeeded"):
    assert response.status_code == 202, response.text
    assert run_once(installation)
    run = client.get(f"{RUNS}/{response.json()['id']}").json()
    assert run["status"] == status, run["error"]
    return run


def test_file_to_mapping_and_replay(client, sources, binding, submit):
    register(client)
    token = uuid4()
    initial = client.get(SYNCS).json()[0]
    assert initial["format"] == "csv" and initial["installed"] and initial["latest_run"] is None
    first = upload(client, token=token, filename=r"C:\fakepath\orders.csv")
    assert first.json()["file_name"] == "orders.csv"
    assert first.json()["file_size"] == len(CSV)
    assert client.get(SYNCS).json()[0]["latest_run"] == first.json()
    assert first.status_code == 202, first.text
    assert upload(client, token=token).json()["id"] == first.json()["id"]
    assert upload(client, b"changed", token).status_code == 409
    assert upload(client).status_code == 409
    assert client.get(SOURCE).status_code == 404
    created = finish(client, sources, first)
    assert created["row_count"] == 2
    assert created["file_sha256"]
    assert created["output"] == client.get(SOURCE).json()["snapshot"]
    assert created["output"] == client.get(SYNCS).json()[0]["checkpoint"]
    assert "raw.delivery" in client.get(f"{ROOT}/sources").json()
    assert upload(client, token=token).json() == created
    binding["sources"]["orders"]["table"] = "raw.delivery"
    validated = client.post(f"{ROOT}/bindings/validate", json=binding)
    assert validated.status_code == 200, validated.text
    assert validated.json()["inputs"]["raw.delivery"] == created["output"]
    revision = client.post(f"{ROOT}/bindings", json=binding)
    assert revision.status_code == 201, revision.text
    mapping = submit(revision.json()["id"])
    assert run_once(sources)
    result = client.get(f"{ROOT}/runs/{mapping['id']}").json()
    assert result["status"] == "succeeded", result
    changed = finish(client, sources, upload(client, b"id,check_id,is_open\nwo103,c1,false\n"))
    assert changed["output"]["uuid"] == created["output"]["uuid"]
    assert changed["output"]["snapshot_id"] != created["output"]["snapshot_id"]
    assert changed["row_count"] == 1
    assert client.get(SOURCE, params={"preview_limit": 3}).json()["preview"]["rows"] == [{"id": "wo103", "check_id": "c1", "is_open": False}]
    replay = client.post(f"{ROOT}/runs/{mapping['id']}/replay", json={"request_id": str(uuid4())})
    assert replay.json()["inputs"]["raw.delivery"] == created["output"]
    assert run_once(sources)
    assert client.get(f"{ROOT}/runs/{replay.json()['id']}").json()["status"] == "succeeded"
    failed = finish(client, sources, upload(client, b"unexpected\n1\n"), "failed")
    assert "schema" in failed["error"]
    sync = client.get(SYNCS).json()[0]
    assert sync["latest_run"] == failed and sync["checkpoint"] == changed["output"]
    assert sync["last_success_at"] == changed["finished_at"]
    assert client.get(SOURCE).json()["snapshot"] == changed["output"]
    assert [run["id"] for run in client.get(RUNS, params={"sync": "orders"}).json()] == [failed["id"], changed["id"], created["id"]]


def test_excel_sheet_and_bad_file(client, sources):
    register(client, "shifts")
    workbook = Workbook()
    sheet = workbook.create_sheet("Shifts")
    sheet.append(["site", "hours"])
    sheet.append(["Toledo", 8])
    stream = io.BytesIO()
    workbook.save(stream)
    run = finish(client, sources, upload(client, stream.getvalue()))
    assert client.get(SOURCE, params={"preview_limit": 1}).json()["preview"]["rows"] == [{"site": "Toledo", "hours": 8}]
    finish(client, sources, upload(client, b"invalid"), "failed")
    assert client.get(SOURCE).json()["snapshot"] == run["output"]


def test_parquet_and_empty_replace(client, sources):
    register(client, "checks")
    for values in [[1, 2, 3], []]:
        stream = io.BytesIO()
        pq.write_table(pa.table({"id": pa.array(values, type=pa.int64())}), stream)
        run = finish(client, sources, upload(client, stream.getvalue()))
        assert run["row_count"] == len(values)


def test_sql_schedule(client, sources, tmp_path, monkeypatch):
    path = tmp_path / "erp.db"
    monkeypatch.setenv("LOCAL_READ_URL", f"sqlite:///{path}")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE production_orders(id integer, name text)")
        db.execute("CREATE TABLE secret(private text)")
        db.execute("INSERT INTO production_orders VALUES (123, 'Valve')")
    inspected = client.get(f"{ROOT}/connections/local/resources")
    assert inspected.status_code == 200, inspected.text
    assert [r["name"] for r in inspected.json()] == ["orders"]
    assert set(inspected.json()[0]["fields"]) == {"id", "name"}
    register(client, "orders", "local", interval_seconds=600)
    assert run_once(sources)
    assert client.get(SOURCE, params={"preview_limit": 1}).json()["preview"]["rows"] == [{"id": 123, "name": "Valve"}]
    assert not run_once(sources)
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM production_orders")
    token = uuid4()
    run = finish(client, sources, submit_sql(client, token))
    assert run["row_count"] == 0
    assert submit_sql(client, token).json() == run
    assert upload(client).status_code == 422


def test_only_new_rows(client, sources, tmp_path, monkeypatch):
    path = tmp_path / "erp.db"
    monkeypatch.setenv("LOCAL_READ_URL", f"sqlite:///{path}")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE production_orders(id integer, name text, made date)")
        db.execute("INSERT INTO production_orders VALUES (1, 'Seal', '2019-12-31'), (2, 'Valve', '2020-01-01')")
    selection = {"mode": "append", "cursor": "id", "since": {"column": "made", "day": "2020-01-01"}}
    register(client, "orders", "local", **selection)
    assert selection.items() <= client.get(SYNCS).json()[0].items()
    first = finish(client, sources, submit_sql(client))
    assert first["row_count"] == 1
    assert finish(client, sources, submit_sql(client))["output"] == first["output"]

    with sqlite3.connect(path) as db:
        db.execute("UPDATE production_orders SET name = 'Pump' WHERE id = 2")
        db.execute("INSERT INTO production_orders VALUES (3, 'Gauge', '2024-05-06'), (4, 'Hose', '2018-05-06')")
    # The worker stops after Iceberg accepted the new row but before the ledger did.
    assert submit_sql(client).status_code == 202
    lost = worker.claim(sources)
    worker._prepare(sources, lost).commit_transaction()
    assert worker._finish(lost, None, "Worker stopped")
    assert client.get(SOURCE).json()["snapshot"] == first["output"]
    added = finish(client, sources, submit_sql(client))
    assert added["row_count"] == 2
    rows = client.get(SOURCE, params={"preview_limit": 3}).json()["preview"]["rows"]
    assert {(row["id"], row["name"]) for row in rows} == {(2, "Valve"), (3, "Gauge")}

    again = finish(client, sources, client.post(f"{SYNCS}/orders/runs", json={"request_id": str(uuid4()), "reload": True}))
    rows = client.get(SOURCE, params={"preview_limit": 3}).json()["preview"]["rows"]
    assert again["row_count"] == 2 and {row["name"] for row in rows} == {"Pump", "Gauge"}


def test_new_rows_need_a_growing_number(client, sources, tmp_path, monkeypatch):
    body = {"name": "orders", "connection": "local", "resource": "orders", "destination": "raw.delivery"}
    assert client.post(SYNCS, json={**body, "mode": "append"}).status_code == 422
    assert client.post(SYNCS, json={**body, "cursor": "id"}).status_code == 422
    files = {**body, "connection": "uploads", "resource": "checks"}
    assert client.post(SYNCS, json={**files, "mode": "append", "cursor": "id"}).status_code == 422
    path = tmp_path / "erp.db"
    monkeypatch.setenv("LOCAL_READ_URL", f"sqlite:///{path}")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE production_orders(id integer, name text)")
        db.execute("INSERT INTO production_orders VALUES (1, 'Seal')")
    register(client, "orders", "local", mode="append", cursor="name")
    assert "must be a number" in finish(client, sources, submit_sql(client), "failed")["error"]
    other = {**body, "name": "lots", "destination": "raw.lots", "mode": "append", "cursor": "missing"}
    assert client.post(SYNCS, json=other).status_code == 201
    run = finish(client, sources, client.post(f"{SYNCS}/lots/runs", json={"request_id": str(uuid4())}), "failed")
    assert run["error"] == "Unknown source columns ['missing']"


def test_postgres_full_refresh(client, sources, monkeypatch):
    monkeypatch.setenv("ERP_READ_URL", os.environ["DATABASE_URL"])
    with get_engine().begin() as db:
        schema = db.scalar(text("SELECT current_schema()"))
        db.execute(text("CREATE TABLE orders (order_id BIGINT, site TEXT, done BOOLEAN)"))
        db.execute(text("INSERT INTO orders VALUES (1, 'Detroit', false), (2, 'Toledo', true)"))
    sources.connections["erp"] = SQLConnection(connector="postgresql", url_env="ERP_READ_URL", resources={"orders": "orders"}, schema_name=schema)
    register(client, "orders", "erp")
    first = finish(client, sources, submit_sql(client))
    assert first["row_count"] == 2
    inventory = client.get(SYNCS)
    assert inventory.json()[0]["latest_run"] == first
    assert first["file_name"] is None and first["file_size"] is None
    assert "ERP_READ_URL" not in inventory.text and "url_env" not in inventory.text
    with get_engine().begin() as db:
        db.execute(text("DELETE FROM orders WHERE order_id=1"))
    url = "/ontology/management/sources/raw.delivery"
    config = {
        "table_uuid": first["output"]["uuid"],
        "expected_version": 0,
        "owner": "Planning",
        "natural_key": ["order_id"],
        "update_mode": "snapshot",
        "correction_policy": "replace",
    }
    assert client.put(url, json=config).is_success
    body = {"request_id": str(uuid4()), "source_version": 1, "complete_through": "2025-06-10T15:00:00-04:00"}
    refresh = finish(client, sources, client.post(f"{SYNCS}/orders/runs", json=body))
    receipt = client.get(f"{url}/coverage").json()
    assert receipt["snapshot_id"] == refresh["output"]["snapshot_id"]
    assert datetime.fromisoformat(receipt["complete_through"]) == datetime.fromisoformat(body["complete_through"])
    assert refresh["row_count"] == 1
    assert refresh["output"]["uuid"] == first["output"]["uuid"]
    assert client.get(SOURCE, params={"preview_limit": 1}).json()["preview"]["rows"] == [{"order_id": 2, "site": "Toledo", "done": True}]


def test_extraction_commit_recovery(client, sources):
    register(client)
    first = finish(client, sources, upload(client))
    token = uuid4()
    data = b"id,check_id,is_open\nwo105,c1,false\n"
    pending = upload(client, data, token)
    assert pending.status_code == 202
    old = worker.claim(sources)
    assert old is not None and worker.claim(sources) is None
    prepared = worker._prepare(sources, old)
    table = prepared.commit_transaction()
    head = str(table.current_snapshot().snapshot_id)
    assert head != first["output"]["snapshot_id"]
    assert client.get(SOURCE).json()["snapshot"] == first["output"]
    with get_engine().begin() as db:
        db.execute(update(OntologySyncRun).where(OntologySyncRun.id == old.run_id).values(lease_until=func.now()))
    get_engine().dispose()
    assert upload(client, data, token).json()["id"] == old.run_id
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(worker.claim, [sources, sources]))
    new, = [claim for claim in claims if claim is not None]
    assert new.request_id == token and new.claim_id != old.claim_id
    assert not worker._finish(old, None, "late failure")
    assert worker.execute(sources, new)
    result = client.get(f"{RUNS}/{old.run_id}").json()
    assert result["status"] == "succeeded" and result["attempt"] == 2
    assert result["output"]["snapshot_id"] == head
    assert client.get(SOURCE).json()["snapshot"] == result["output"]


def test_inventory_and_guards(client, sources, monkeypatch):
    assert {item["name"] for item in client.get(f"{ROOT}/connectors").json()} == {"postgresql", "mysql", "mssql", "sqlite", "files"}
    catalog = client.get(f"{ROOT}/connections")
    assert "url_env" not in catalog.text and "ERP_READ_URL" not in catalog.text
    assert client.get(f"{ROOT}/connections/uploads/resources").json()[-1] == {"name": "shifts", "format": "xlsx", "sheet": "Shifts"}
    monkeypatch.setenv("ERP_READ_URL", "sqlite:///sensitive-url")
    error = client.get(f"{ROOT}/connections/erp/resources")
    assert error.status_code == 409 and "sensitive-url" not in error.text
    body = register(client)
    assert client.post(SYNCS, json=body).status_code == 409
    for fields, code in [
        ({"destination": "raw.orders", "query": "SELECT 1"}, 422),
        ({"interval_seconds": 60}, 422),
        ({"resource": "unknown"}, 404),
        ({"destination": "published.stolen"}, 422),
        ({"name": "alternate", "destination": "raw.depots"}, 409),
        ({"name": "alternate"}, 409),
    ]:
        assert client.post(SYNCS, json={**body, **fields}).status_code == code
    assert submit_sql(client).status_code == 422
    assert upload(client, b"").status_code == 422
    monkeypatch.setattr("src.routes.ontology.ingestion.MAX_UPLOAD", 10)
    assert upload(client).status_code == 413
    assert client.get(RUNS).json() == []


def test_existing_receipts_survive_metadata_upgrade(client, sources):
    register(client)
    receipt = finish(client, sources, upload(client))
    engine = get_engine()
    with engine.begin() as db:
        db.execute(text("ALTER TABLE ontology_sync_runs DROP COLUMN file_name, DROP COLUMN file_size"))
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(engine)
    prepare_ledger(engine, sources)
    check_worker_schema(engine)
    sync = client.get(SYNCS).json()[0]
    assert sync["checkpoint"] == receipt["output"]
    assert sync["latest_run"] == {**receipt, "file_name": None, "file_size": None}


def test_sync_inventory_includes_pending_and_changed_resources(client, sources):
    register(client)
    first = finish(client, sources, upload(client))
    body = {"name": "shifts", "destination": "raw.shifts", "connection": "uploads", "resource": "shifts"}
    assert client.post(SYNCS, json=body).status_code == 201
    sources.connections["uploads"].resources.pop("inspections")
    orders, shifts = client.get(SYNCS).json()
    assert not orders["installed"] and orders["latest_run"] == first
    assert shifts["installed"] and shifts["latest_run"] is None and shifts["checkpoint"] is None
    assert shifts["format"] == "xlsx" and shifts["sheet"] == "Shifts"
