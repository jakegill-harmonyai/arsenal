"""Coordinated source reads, exact export manifests and recovery with real Iceberg commits."""

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from refresh_factory import PREVIEW, REPORT, finish
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from examples.erp.seed import datasets
from ontology.connectors import FileConnection, SQLConnection
from ontology.iceberg import pin
from src.lib.db.session import get_engine
from src.models.ontology.model import OntologySyncRun
from src.services.ontology.ingestion import worker
from src.worker import sync_once

GROUPS = "/ontology/extraction-groups"
GROUP = GROUPS + "/erp"
EXPORTS = GROUP + "/extractions"
SYNCS = "/ontology/syncs"
FILES = {"orders": b"id,amount\n1,20\n", "lots": b"id,number\n1,42\n"}


def register(client, names, connection="erp", **options):
    for name in names:
        body = {"name": name, "resource": name, "connection": connection, "destination": f"raw.export_{name}", **options}
        result = client.post(SYNCS, json=body)
        assert result.status_code == 201, result.text


def group(client, names=("orders", "lots"), **settings):
    return client.post(GROUPS, json={"name": "erp", "syncs": list(names), **settings})


def stage(client, name, data):
    response = client.put(GROUP + "/files/" + name, content=data, headers={"content-type": "application/octet-stream"})
    assert response.is_success, response.text
    return response.json()["sha256"]


def manifest(client, files=FILES):
    return {"request_id": str(uuid4()), "files": {name: stage(client, name, data) for name, data in files.items()}}


def queue(client, body):
    result = client.post(EXPORTS, json=body)
    assert result.status_code == 202, result.text
    return result.json()


def detail(client, export):
    return client.get(f"/ontology/extractions/{export['id']}").json()


def pins(client):
    return {s["name"]: s["checkpoint"] for s in client.get(SYNCS).json()}


@pytest.fixture
def files(client, installation):
    installation.connections["erp"] = FileConnection(connector="files", resources={key: {"format": "csv"} for key in [*FILES, "calendar"]})
    register(client, [*FILES, "calendar"])
    return installation


def test_manifest_is_complete_exclusive_and_idempotent(client, files):
    assert group(client, ["orders"]).status_code == 422
    assert group(client, ["orders", "orders"]).status_code == 422
    assert group(client, interval_seconds=600).status_code == 422
    assert group(client, ["lots", "missing"]).status_code == 404
    assert group(client).status_code == 201
    assert group(client, ["orders", "calendar"], name="other").status_code == 409
    response = client.post(
        f"{SYNCS}/orders/uploads", params={"request_id": str(uuid4())}, content=FILES["orders"], headers={"content-type": "application/octet-stream"}
    )
    assert response.status_code == 409
    request = manifest(client)
    digests = request["files"]
    for invalid, code in [({"lots": digests["lots"]}, 422), (digests | {"calendar": "0" * 64}, 422), (digests | {"lots": "0" * 64}, 409)]:
        assert client.post(EXPORTS, json=request | {"files": invalid}).status_code == code
    assert client.get(EXPORTS).json() == []
    assert not sync_once(files)
    first = queue(client, request)
    assert queue(client, request) == first
    assert client.post(EXPORTS, json=request | {"files": digests | {"lots": "0" * 64}}).status_code == 409
    assert client.post(EXPORTS, json=request | {"request_id": str(uuid4())}).status_code == 409
    assert sync_once(files)
    done = detail(client, first)
    assert done["status"] == "succeeded", done
    assert queue(client, request) == done
    assert client.get(GROUPS).json()[0]["ready"]
    previous = pins(client)
    assert all(previous[m["sync"]] == m["output"] for m in done["members"])
    broken = queue(client, manifest(client, FILES | {"lots": b"bad\n1\n"}))
    assert sync_once(files)
    assert pins(client) == previous
    failed = detail(client, broken)
    assert failed["status"] == "failed"
    assert all(m["status"] == "failed" and "lots:" in m["error"] for m in failed["members"])
    assert client.get(EXPORTS, params={"before": broken["id"]}).json() == [done]
    assert client.post(
        f"{SYNCS}/calendar/uploads", params={"request_id": str(uuid4())}, content=FILES["lots"], headers={"content-type": "application/octet-stream"}
    ).is_success
    assert sync_once(files)
    assert pins(client)["calendar"]
    assert client.get("/ontology/extractions/999999").status_code == 404


def test_claim_and_partial_iceberg_commit_recovery(client, files, monkeypatch):
    assert group(client).is_success
    first = queue(client, manifest(client))
    assert sync_once(files)
    assert detail(client, first)["status"] == "succeeded"
    prior = pins(client)
    request = manifest(client)
    second = queue(client, request)
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(worker.claim, [files, files]))
    (original,) = [c for c in claims if c]
    with Session(get_engine()) as session:
        assert worker.renew(session, original)
        renewed = session.scalars(select(OntologySyncRun).where(OntologySyncRun.claim_id == original.claim_id)).all()
        assert len(renewed) == len(FILES)
        assert all(run.lease_until > datetime.now(UTC) for run in renewed)
    real_publish = worker._publish

    def interrupted(session, run, attempt, prepared):
        if attempt.sync.name == "lots":
            raise ConnectionResetError("crash between Iceberg commits")
        real_publish(session, run, attempt, prepared)

    with monkeypatch.context() as patch:
        patch.setattr(worker, "_publish", interrupted)
        assert not worker.execute(files, original)
    assert detail(client, second)["status"] == "running"
    assert pins(client) == prior
    partial = str(pin(files.catalog, "raw.export_orders").snapshot_id)
    assert partial != prior["orders"]["snapshot_id"]
    assert client.get("/ontology/sources/raw.export_orders").json()["snapshot"] == prior["orders"]
    with get_engine().begin() as db:
        db.execute(update(OntologySyncRun).where(OntologySyncRun.claim_id == original.claim_id).values(lease_until=func.now()))
    replacement = worker.claim(files)
    assert replacement.claim_id != original.claim_id
    with Session(get_engine()) as session:
        assert not worker.renew(session, original)
    assert not worker._finish(original, None, "late failure")
    assert worker.execute(files, replacement)
    result = queue(client, request)
    assert result["status"] == "succeeded"
    current = pins(client)
    assert current["orders"]["snapshot_id"] != partial
    assert all(current[s] != prior[s] for s in FILES)
    assert all(m["attempt"] == 2 and m["output"] == current[m["sync"]] for m in result["members"])


def test_postgres_uses_one_snapshot_and_group_schedule(client, installation, monkeypatch):
    monkeypatch.setenv("ERP_READ_URL", os.environ["DATABASE_URL"])
    with get_engine().begin() as db:
        schema = db.scalar(text("SELECT current_schema()"))
        for name in FILES:
            db.exec_driver_sql(f"CREATE TABLE {name} (id BIGINT, batch BIGINT)")
            db.exec_driver_sql(f"INSERT INTO {name} VALUES (1, 10)")
    installation.connections["erp"] = SQLConnection(
        connector="postgresql", url_env="ERP_READ_URL", resources={key: key for key in FILES}, schema_name=schema
    )
    register(client, FILES)
    assert group(client, interval_seconds=300).status_code == 201
    assert client.post(SYNCS + "/orders/runs", json={"request_id": str(uuid4())}).status_code == 409
    real_prepare = worker._prepare

    def concurrent_change(installation, attempt, session):
        result = real_prepare(installation, attempt, session)
        if attempt.sync.name == "orders":
            with get_engine().begin() as db:
                for name in FILES:
                    db.exec_driver_sql(f"UPDATE {name} SET batch=11")
        return result

    def batches():
        return [client.get(f"/ontology/sources/raw.export_{name}?preview_limit=1").json()["preview"]["rows"][0]["batch"] for name in FILES]

    with monkeypatch.context() as patch:
        patch.setattr(worker, "_prepare", concurrent_change)
        assert sync_once(installation)
    (first,) = client.get(EXPORTS).json()
    assert first["status"] == "succeeded", first
    assert batches() == [10, 10]
    assert not sync_once(installation)
    second = queue(client, {"request_id": str(uuid4())})
    assert sync_once(installation)
    assert detail(client, second)["status"] == "succeeded"
    assert batches() == [11, 11]


@pytest.mark.parametrize("client", ["erp"], indirect=True)
def test_lookup_refresh_and_historical_replay(client, factory, installation, submit):
    def report_rows(run):
        output = run["output"]
        table = installation.catalog.load_table(output["table"])
        return table.scan(snapshot_id=int(output["snapshot_id"])).to_arrow().sort_by("site").to_pylist()

    def preview():
        rows = client.post(PREVIEW, json={}).json()
        return next(row for row in rows if row["pipeline"] == REPORT)

    tables = ["inspections", "cells"]
    initial = client.get(f"/ontology/publications/{REPORT}").json()
    assert group(client, tables).is_success
    assert all(pins(client)[name] is None for name in tables)
    assert preview()["state"] == "blocked"
    assert client.get(f"/ontology/publications/{REPORT}").json()["id"] == initial["id"]
    assert client.post("/ontology/runs", json={"binding_id": factory[REPORT], "request_id": str(uuid4())}).status_code == 422
    replay = client.post(f"/ontology/runs/{initial['id']}/replay", json={"request_id": str(uuid4())})
    assert finish(installation, client, replay.json())["inputs"] == initial["inputs"]

    def parquet(rows):
        stream = BytesIO()
        pq.write_table(pa.Table.from_pylist(rows), stream)
        return stream.getvalue()

    data = datasets()
    payload = {name: parquet(data["erp_" + name]) for name in tables}
    first = queue(client, manifest(client, payload))
    assert sync_once(installation)
    assert detail(client, first)["status"] == "succeeded"
    assert preview()["state"] == "ready"
    first_run = finish(installation, client, submit(factory[REPORT]))
    assert first_run["extractions"] == {"raw.factory_" + name: first["id"] for name in tables}
    raw = client.get("/ontology/sources/raw.factory_inspections").json()["snapshot"]
    version = {
        "table_uuid": raw["uuid"],
        "expected_version": 0,
        "owner": "Quality",
        "natural_key": ["inspection_no"],
        "correction_policy": "replace",
        "update_mode": "snapshot",
    }
    assert client.put("/ontology/management/sources/raw.factory_inspections", json=version).is_success
    cutoff = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    bad = queue(client, manifest(client, payload | {"cells": b"corrupt file"}))
    assert sync_once(installation)
    assert detail(client, bad)["status"] == "failed"
    assert preview()["state"] == "blocked"
    unchanged = finish(installation, client, submit(factory[REPORT]))
    assert unchanged["inputs"] == first_run["inputs"]
    assert report_rows(unchanged) == report_rows(first_run)

    payload["cells"] = parquet([row | {"plant": "New plant"} for row in data["erp_cells"]])
    body = manifest(client, payload) | {"coverage": {"inspections": {"source_version": 1, "complete_through": cutoff}}}
    invalid = {"inspections": {"source_version": 2, "complete_through": cutoff}}
    assert client.post(EXPORTS, json=body | {"coverage": invalid}).status_code == 409
    second = queue(client, body)
    assert client.post(EXPORTS, json=body | {"coverage": {}}).status_code == 409
    assert sync_once(installation)
    new = finish(installation, client, submit(factory[REPORT]))
    assert report_rows(new) != report_rows(first_run)
    assert new["extractions"] == {"raw.factory_" + name: second["id"] for name in tables}
    assert client.get(f"/ontology/publications/{REPORT}").json()["extractions"] == new["extractions"]
    for part in detail(client, second)["members"]:
        assert new["inputs"]["raw.factory_" + part["sync"]] == part["output"]
    assert datetime.fromisoformat(new["source_semantics"]["raw.factory_inspections"]["complete_through"]) == datetime.fromisoformat(cutoff)
    replay = client.post(f"/ontology/runs/{first_run['id']}/replay", json={"request_id": str(uuid4())})
    completed = finish(installation, client, replay.json())
    assert report_rows(completed) == report_rows(first_run)
    assert completed["inputs"] == first_run["inputs"]
    assert completed["extractions"] == first_run["extractions"]


def test_sqlite_group_guards_and_resource_changes(client, installation, tmp_path, monkeypatch):
    path = tmp_path / "source.db"
    monkeypatch.setenv("ERP_READ_URL", f"sqlite:///{path}")
    with sqlite3.connect(path) as db:
        for name in FILES:
            db.execute(f"CREATE TABLE {name}(id INTEGER)")
            db.execute(f"INSERT INTO {name} VALUES (1)")
    installation.connections["erp"] = SQLConnection(
        connector="sqlite", url_env="ERP_READ_URL", resources={name: name for name in [*FILES, "calendar"]}
    )
    installation.connections["another"] = SQLConnection(connector="sqlite", url_env="ERP_READ_URL", resources={"shifts": "lots"})
    register(client, FILES)
    register(client, ["calendar"], interval_seconds=300)
    register(client, ["shifts"], connection="another")
    assert group(client, ["orders", "shifts"]).status_code == 422
    assert group(client, ["orders", "calendar"]).status_code == 409
    assert group(client).is_success
    # The independent scheduled sync is due immediately. Give it an installed relation too.
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE calendar(id INTEGER)")
    first = queue(client, {"request_id": str(uuid4())})
    assert sync_once(installation)
    assert detail(client, first)["status"] == "succeeded"
    previous = pins(client)
    second = queue(client, {"request_id": str(uuid4())})
    installation.connections["erp"].resources["lots"] = "orders"
    assert sync_once(installation)
    assert sync_once(installation)
    failed = detail(client, second)
    assert failed["status"] == "failed"
    assert failed["members"][0]["error"].startswith("lots:")
    assert pins(client)["orders"] == previous["orders"]
