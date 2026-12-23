"""Exercise the producer protocol, partial commits and deterministic replay on a real ledger."""

from uuid import uuid4

import pyarrow as pa
import pytest
from sqlalchemy import func, update
from sqlalchemy.orm import Session
from test_population import CONNECTIONS, SPEC, R, bind, finalize, ok, sync, upload
from test_source_semantics import define

from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.models.ontology.model import OntologyRun, OntologySyncRun
from src.services.ontology.ingestion import worker
from src.services.ontology.ingestion.profiles import with_connections
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["empty"], indirect=True)
BASE = "/ontology/syncs/orders"
BATCHES = BASE + "/batches"
TABLE = "raw.orders"
DATA = b"lot_no,lot_label,units\nA,Cut,5\nB,Drill,6\nC,Finish,8\n"


def start(client, *, data=DATA, mode="changes", policy="supersede"):
    ok(client.post(CONNECTIONS, json={"name": "incoming"}))
    ok(client.post(CONNECTIONS + "/incoming/resources", json={"name": "orders", "format": "csv"}))
    sync(client, "incoming", "orders", TABLE)
    upload(client, "orders", data)
    ok(define(client, TABLE, "lot_no", update_mode=mode, correction_policy=policy))
    with Session(get_engine()) as session:
        return with_connections(session, Installation(seed=False))


def history(client):
    return ok(client.get(BATCHES))


def payload(client, events):
    current = history(client)
    return {
        "batch_id": str(uuid4()),
        "extraction_id": str(uuid4()),
        "source_version": 1,
        "after": current["cursor"],
        "through": max(entry["position"] for entry in events),
        "base_snapshot_id": current["checkpoint"]["snapshot_id"],
        "events": events,
    }


def change(position, key, units, revision=1):
    row = {"lot_no": key}
    if units is not None:
        row.update(units=units, lot_label="Edited")
    return {"position": position, "revision": revision, "op": "put" if units is not None else "delete", "row": row}


def deliver(client, events, status="succeeded"):
    request = payload(client, events)
    ok(client.post(BATCHES, json=request))
    assert run_once(Installation(seed=False))
    result = ok(client.post(BATCHES, json=request))
    assert result["run"]["status"] == status, result
    return result


def current_rows(client):
    rows = ok(client.get(f"/ontology/sources/{TABLE}?preview_limit=10"))["preview"]["rows"]
    return {row["lot_no"]: row["units"] for row in rows}


def test_batch_cursor_revisions_and_late_delete(client):
    installation = start(client)
    first = payload(client, [change(2, "D", 3), change(1, "A", 6)])
    assert client.post(BATCHES, json=first | {"after": 1}).status_code == 422
    assert client.post(BATCHES, json=first | {"base_snapshot_id": "1"}).status_code == 409
    assert client.post(BATCHES, json=first | {"source_version": 2}).status_code == 409
    receipt = ok(client.post(BATCHES, json=first))
    assert ok(client.post(BATCHES, json=first | {"events": list(reversed(first["events"]))})) == receipt
    assert client.post(BATCHES, json=first | {"extraction_id": str(uuid4())}).status_code == 409
    assert client.post(BATCHES, json=first | {"batch_id": str(uuid4())}).status_code == 409
    assert history(client)["cursor"] == 0
    assert run_once(Installation(seed=False))
    confirmed = ok(client.post(BATCHES, json=first))
    assert confirmed["run"]["status"] == "succeeded", confirmed
    assert current_rows(client) == {"A": 6, "B": 6, "C": 8, "D": 3}
    assert history(client)["cursor"] == 2
    (inventory,) = ok(client.get("/ontology/syncs"))
    assert inventory["mode"] == "incremental"
    assert inventory["latest_run"]["batch"] == confirmed["run"]["batch"]
    assert ok(client.get("/ontology/sync-runs"))[0]["batch"]["through"] == "2"
    assert client.post(BATCHES, json=first | {"batch_id": str(uuid4())}).status_code == 409
    assert client.post(BATCHES, json=payload(client, [change(5, "D", 2)]) | {"after": 4}).status_code == 409
    assert (
        client.post(
            BASE + "/uploads", params={"request_id": str(uuid4())}, content=DATA, headers={"content-type": "application/octet-stream"}
        ).status_code
        == 409
    )
    assert define(client, TABLE, "units", 1, update_mode="changes", correction_policy="supersede").status_code == 409
    deliver(client, [change(3, "B", None, 3), change(4, "A", 12, 4)])
    late = deliver(client, [change(5, "B", 9, 2), change(6, "A", None, 2)])
    assert late["applied_count"] == 0
    assert current_rows(client) == {"A": 12, "C": 8, "D": 3}
    assert history(client)["cursor"] == 6
    assert ok(client.post(BATCHES, json=first)) == confirmed
    journal = installation.catalog.load_table(late["journal"]["table"]).scan().to_arrow().to_pylist()
    assert len(journal) == 6
    assert {entry["position"] for entry in journal if not entry["applied"]} == {5, 6}
    assert {entry["position"] for entry in journal if entry["op"] == "delete"} == {3, 6}
    deliver(client, [change(7, "D", 7, 1)], "failed")
    assert history(client)["cursor"] == 6
    deliver(client, [change(7, "D", 7, 2)])
    assert current_rows(client)["D"] == 7


@pytest.mark.parametrize("point", ["journal", "both"])
def test_lost_commit_recovers_the_same_batch(client, monkeypatch, point):
    installation = start(client)
    body = payload(client, [change(1, "A", 11), change(2, "D", 4)])
    ok(client.post(BATCHES, json=body))
    claim = worker.claim(installation)
    name = "commit_journal" if point == "journal" else "_publish"
    original = getattr(worker, name)

    def interrupt(*args):
        original(*args)
        raise ConnectionResetError

    with monkeypatch.context() as patch:
        patch.setattr(worker, name, interrupt)
        assert not worker.execute(installation, claim)
    assert history(client)["cursor"] == 0
    assert current_rows(client) == {"A": 5, "B": 6, "C": 8}
    with get_engine().begin() as db:
        db.execute(update(OntologySyncRun).where(OntologySyncRun.claim_id == claim.claim_id).values(lease_until=func.now()))
    assert run_once(Installation(seed=False))
    receipt = ok(client.post(BATCHES, json=body))
    assert receipt["run"]["status"] == "succeeded", receipt
    assert receipt["run"]["attempt"] == 2
    assert history(client)["cursor"] == 2
    assert current_rows(client) == {"A": 11, "B": 6, "C": 8, "D": 4}
    assert installation.catalog.load_table(receipt["journal"]["table"]).scan().to_arrow().num_rows == 2


def test_insert_only_and_invalid_events(client):
    start(client, mode="append", policy="none")
    assert client.post(BATCHES, json=payload(client, [change(1, "B", None)])).status_code == 422
    deliver(client, [change(1, "A", 10)], "failed")
    deliver(client, [change(1, "D", "invalid")], "failed")
    assert history(client)["cursor"] == 0
    deliver(client, [change(1, "D", 2)])
    assert history(client)["cursor"] == 1
    assert current_rows(client)["D"] == 2


def finish_report(client, run):
    assert run_once(Installation(seed=False))
    result = ok(client.get(f"{R}/{run['id']}"))
    assert result["status"] == "succeeded", result
    return result


@pytest.mark.parametrize("grouped", [False, True])
def test_partial_refresh_matches_full_replay(client, submit, grouped):
    start(client)
    spec = SPEC
    if grouped:
        spec = SPEC | {
            "steps": [*SPEC["steps"], {"operation": "group", "input": "selected", "id": "counts", "by": ["units"], "count": "lots_count"}],
            "output": {"step": "counts", "key": ["units"]},
        }
    pipeline = finalize(client, spec)
    binding = bind(client, pipeline, TABLE)
    initial = finish_report(client, submit(binding))
    assert "incremental" not in initial
    batch = deliver(client, [change(1, "A", 6)])
    updated = finish_report(client, submit(binding))
    assert updated["incremental"] == {"base_run_id": initial["id"], "affected_keys": 2 if grouped else 1}
    assert updated["batches"][TABLE]["batch_id"] == batch["batch_id"]
    if grouped:
        rows = ok(client.get(f"{R}/{updated['id']}/rows"))["rows"]
        assert {row["units"]: row["lots_count"] for row in rows} == {6: 2, 8: 1}
    deliver(client, [change(2, "B", None, 2)])
    removed = finish_report(client, submit(binding))
    assert removed["incremental"]["affected_keys"] == 1
    for original in [updated, removed]:
        replay = finish_report(client, ok(client.post(f"{R}/{original['id']}/replay", json={"request_id": str(uuid4())})))
        assert "incremental" not in replay
        assert replay["inputs"] == original["inputs"]
        assert replay["batches"] == original["batches"]
        assert ok(client.get(f"/ontology/publications/{pipeline}"))["id"] == removed["id"]


def test_temporal_lookup_correction_invalidates_only_matching_inspections(client, submit):
    installation = Installation(seed=False)
    spec = {
        "name": "checks",
        "inputs": {"checks": {"fields": {"id": "string", "site": "string"}, "key": ["id"]}},
        "steps": [{"operation": "project", "input": "checks", "fields": ["id", "site"], "id": "result"}],
        "output": {"step": "result", "key": ["id"]},
    }
    pipeline = finalize(client, spec)
    lookup = {
        "table": "raw.erp_cells",
        "match": {"division": "division", "cell_no": "cell_no"},
        "effective": {"at": "inspected_at", "start": "valid_from", "end": "valid_to"},
        "columns": {"site": "plant"},
    }
    binding = ok(
        client.post(
            "/ontology/bindings",
            json={
                "pipeline": pipeline,
                "sources": {"checks": {"table": "raw.erp_inspections", "columns": {"id": "inspection_no"}, "lookups": [lookup]}},
            },
        )
    )["id"]
    original = finish_report(client, submit(binding))
    cells = installation.catalog.load_table("raw.erp_cells")
    before = cells.scan().to_arrow()
    rows = before.to_pylist()
    moved = next(row for row in rows if row["valid_to"])

    def inside(row):
        return all(row[k] == moved[k] for k in ("cell_no", "division")) and moved["valid_from"] <= row["inspected_at"] < moved["valid_to"]

    checks = installation.catalog.load_table("raw.erp_inspections").scan().to_arrow().to_pylist()
    expected = sum(map(inside, checks))
    assert 0 < expected < len(checks)
    moved["plant"] = "New site"
    cells.overwrite(pa.Table.from_pylist(rows, schema=before.schema))
    updated = finish_report(client, submit(binding))
    assert updated["incremental"] == {"base_run_id": original["id"], "affected_keys": expected}
    finish_report(client, ok(client.post(f"{R}/{updated['id']}/replay", json={"request_id": str(uuid4())})))


def test_verification_refuses_mismatched_and_missing_evidence(client, submit):
    installation = start(client)
    pipeline = finalize(client)
    binding = bind(client, pipeline, TABLE)
    initial = finish_report(client, submit(binding))
    deliver(client, [change(1, "A", 10)])
    updated = finish_report(client, submit(binding))
    assert updated["incremental"]["affected_keys"] == 1
    # Simulate a wrong prior result, then remove that result from the disposable catalog.
    with get_engine().begin() as db:
        prior = db.scalar(OntologyRun.__table__.select().with_only_columns(OntologyRun.output).where(OntologyRun.id == initial["id"]))
        db.execute(update(OntologyRun).where(OntologyRun.id == updated["id"]).values(output=prior))
    for reason in ["Full replay differs", "Source table unavailable"]:
        replay = ok(client.post(f"{R}/{updated['id']}/replay", json={"request_id": str(uuid4())}))
        assert run_once(Installation(seed=False))
        row = ok(client.get(f"{R}/{replay['id']}"))
        assert row["status"] == "failed" and reason in row["error"], row
        if reason.startswith("Full"):
            installation.catalog.drop_table(initial["output"]["table"])
    deliver(client, [change(2, "C", 10)])
    rebuilt = finish_report(client, submit(binding))
    assert "incremental" not in rebuilt


def test_bad_baseline_can_be_repaired_before_first_commit(client):
    start(client, data=DATA + b"A,Duplicate,5\n")
    deliver(client, [change(1, "B", 2)], "failed")
    assert history(client)["cursor"] == 0
    upload(client, "orders", DATA)
    deliver(client, [change(1, "B", 2)])
    assert current_rows(client)["B"] == 2
