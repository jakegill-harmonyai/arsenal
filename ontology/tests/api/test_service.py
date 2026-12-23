'''Public API behavior from binding registration to object lookup.'''

import json
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.main import app
from src.schemas.ontology.catalog import Registry
from src.worker import run_once

BINDINGS = "/ontology/bindings"
RUNS = "/ontology/runs"
CURRENT = "/ontology/publications/failures_by_site@1"


def test_registry_reads_legacy_pipeline_definitions():
    """Existing installs can read the previous key, but conflicting inventories are ambiguous."""
    config = {"tables": [], "runtimes": "runtimes.yaml"}
    legacy = Registry.model_validate({**config, "contracts": ["inspections.yaml"]})
    current = Registry.model_validate({**config, "pipeline_definitions": ["inspections.yaml"]})
    assert legacy == current
    assert legacy.model_dump()["pipeline_definitions"] == ["inspections.yaml"]
    with pytest.raises(ValidationError):
        Registry.model_validate({**config, "pipeline_definitions": ["inspections.yaml"], "contracts": ["subjects.yaml"]})


def test_openapi():
    assert json.loads((Path(__file__).resolve().parents[2] / "openapi.json").read_text()) == app.openapi()


@pytest.mark.parametrize("client", ["erp"], indirect=True)
def test_raw_source_preview(client, installation):
    """Raw and lookup tables expose their whole snapshot schema independently of a binding."""
    url = "/ontology/sources/raw.erp_inspections"
    metadata = client.get(url).json()
    assert "preview" not in metadata
    source = client.get(url, params={"preview_limit": 2}).json()
    preview = source.pop("preview")
    assert source == metadata
    assert preview["truncated"] and len(preview["rows"]) == 2
    assert all(list(row) == list(metadata["fields"]) for row in preview["rows"])
    assert all(row["source_system"] == "QMS" and row["inspector_id"] for row in preview["rows"])

    lookup = "/ontology/sources/raw.erp_cells"
    cells = client.get(lookup, params={"preview_limit": 25}).json()
    assert not cells["preview"]["truncated"]
    assert len(cells["preview"]["rows"]) == 5
    assert all(row["cost_center"] for row in cells["preview"]["rows"])

    installation.catalog.load_table("raw.erp_cells").delete()
    cleared = client.get(lookup, params={"preview_limit": 1}).json()
    assert cleared["snapshot"] != cells["snapshot"]
    assert cleared["fields"] == cells["fields"]
    assert cleared["preview"] == {"rows": [], "truncated": False}
    for invalid in (0, 26):
        assert client.get(url, params={"preview_limit": invalid}).status_code == 422
    assert client.get("/ontology/sources/raw.unknown?preview_limit=1").status_code == 404


def test_inventory_and_binding_preflight(client, binding, installation, monkeypatch):
    '''Preflight rejects incompatible fields and unregistered sources.'''
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ontology/sources/raw.depots").json()["fields"]["assigned_at"] == "instant"
    assert client.get("/ontology/sources/raw.batches").status_code == 404
    pipeline = client.get("/ontology/pipelines").json()[0]
    assert pipeline["measures"]["failed_checks"]["grain"] == "checks"
    assert "query" not in pipeline
    selected = installation.runtimes.selection()
    with monkeypatch.context() as patch:
        patch.setattr(installation, "is_runtime_configured", lambda config: False)
        entries = {row["name"]: row for row in client.get("/ontology/runtimes").json()}
        assert not entries[selected]["configured"]
        assert client.post(BINDINGS, json={**binding, "runtime": selected}).status_code == 409
    assert client.post(BINDINGS, json={**binding, "query": "select 1"}).status_code == 422
    validation = client.post(f"{BINDINGS}/validate", json=binding)
    assert validation.status_code == 200, validation.text
    assert isinstance(validation.json()["inputs"]["raw.depots"]["snapshot_id"], str)
    assert client.get(BINDINGS).json()["items"] == []
    lookup = binding["sources"]["inspections"]["lookups"][0]
    lookup["table"] = "raw.quality_log"
    assert client.post(BINDINGS, json=binding).status_code == 422
    lookup["table"] = "raw.depots"
    lookup["columns"]["site"] = "assigned_at"
    assert "expected string" in client.post(BINDINGS, json=binding).json()["detail"]


def test_refresh_replay_and_query(client, register, submit, installation):
    '''Closing orders changes the next refresh while replay preserves the original count.'''
    revision = register()
    first = submit(revision)
    assert first["status"] == "queued"
    assert client.get(CURRENT).status_code == 404
    orders = installation.catalog.load_table("raw.work_orders")
    orders.overwrite(orders.scan().to_arrow().set_column(2, "is_open", pa.array([False] * 3)))
    assert run_once(installation)
    current = client.get(CURRENT).json()
    assert current["id"] == first["id"]
    assert current["engine_version"] and current["status"] == "succeeded"
    assert client.get(f"{RUNS}/{first['id']}/rows?limit=1").json()["truncated"]
    query = {"equals": {"site": "North"}, "fields": ["failed_inspections", "failed_checks", "checks_with_open_work"]}
    result = client.post(f"{CURRENT}/query", json=query)
    assert result.json()["rows"] == [{"failed_inspections": 1, "failed_checks": 2, "checks_with_open_work": 1}], result.text
    for invalid in [{"equals": {"site": True}}, {"fields": ["invalid"]}, {"limit": 501}, {"sql": "select 1"}]:
        assert client.post(f"{CURRENT}/query", json=invalid).status_code == 422
    later = submit(revision)
    assert run_once(installation)
    assert client.post(f"{CURRENT}/query", json=query).json()["rows"][0]["checks_with_open_work"] == 0
    replay = client.post(f"{RUNS}/{first['id']}/replay", json={"request_id": str(uuid4())}).json()
    assert replay["inputs"] == first["inputs"]
    assert run_once(installation)
    rows = client.get(f"{RUNS}/{replay['id']}/rows").json()["rows"]
    assert next(row for row in rows if row["site"] == "North")["checks_with_open_work"] == 1
    assert client.get(CURRENT).json()["id"] == later["id"]
    assert not run_once(installation)
    with TestClient(app) as reopened:
        assert reopened.get(CURRENT).json()["id"] == later["id"]


@pytest.mark.parametrize(
    "client,example,kind,label,other",
    [("fleet", "vehicles", "Vehicle", "West 42", "ProductionBatch"), ("manufacturer", "batches", "ProductionBatch", "Mill 42", "Vehicle")],
    indirect=["client"],
)
def test_object_scope(client, register, submit, installation, example, kind, label, other):
    submit(register(example))
    assert run_once(installation)
    result = client.get(f"/ontology/objects/{kind}/42")
    assert result.json()["label"] == label, result.text
    assert result.json()["interface"] == "Inspectable@1"
    assert client.get(f"/ontology/objects/{other}/42").status_code == 404
    assert client.get(f"/ontology/objects/{kind}/404").status_code == 404


def test_failed_refresh_preserves_current_publication(client, register, submit, installation):
    '''A gap in depot history cannot invalidate the last successful report.'''
    revision = register()
    good = submit(revision)
    assert run_once(installation)
    depots = installation.catalog.load_table("raw.depots")
    depots.overwrite(depots.scan().to_arrow().slice(0, 1))
    bad = submit(revision)
    assert run_once(installation)
    result = client.get(f"{RUNS}/{bad['id']}").json()
    assert result["status"] == "failed" and "no match" in result["error"]
    assert result["output"] is None
    assert client.get(CURRENT).json()["id"] == good["id"]


@pytest.mark.parametrize(
    "client,subject,observations,ref,kind",
    [("fleet", "vehicles", "fleet_observations", "a", "Vehicle"), ("manufacturer", "batches", "manufacturer_observations", "42", "ProductionBatch")],
    indirect=["client"],
)
def test_relationship_targets_follow_installation(client, register, submit, installation, subject, observations, ref, kind):
    for example in [subject, observations]:
        submit(register(example))
        assert run_once(installation)
    path = f"/ontology/objects/Inspection/{ref}"
    source = client.get(path)
    assert source.json()["relationships"]["subject"] == {"object_type": kind, "ref": "42"}, source.text
    target = client.get(f"{path}/relationships/subject")
    assert target.json()["object_type"] == kind and "customer" not in target.json()
    assert client.get(f"{path}/relationships/invalid").status_code == 404
    filtered = client.post("/ontology/publications/observations@1/query", json={"equals": {"completed_at": "2026-01-01T00:00:00Z"}})
    assert filtered.json()["rows"][0]["ref"] == ref


def test_scope_cannot_be_selected_by_the_caller(client, binding):
    assert "customer" not in json.dumps(app.openapi()).lower()
    assert client.get("/ontology/customers").status_code == 404
    assert client.get("/ontology/publications/fleet/failures_by_site@1").status_code == 404
    assert set(client.get("/ontology/object-types").json()) == {"Vehicle", "Inspection"}
    assert set(client.get("/ontology/sources").json()) == {"raw." + t for t in ["inspections", "checks", "work_orders", "depots", "vehicles"]}
    for endpoint in [RUNS, BINDINGS, "/ontology/publications"]:
        assert client.get(endpoint, params={"customer": "fleet"}).status_code == 422
    for action in ["", "/validate", "/preview"]:
        payload = {**binding, "customer": "fleet"}
        if action == "/preview":
            payload["input"] = "inspections"
        assert client.post(BINDINGS + action, json=payload).status_code == 422
    assert client.get(BINDINGS).json()["items"] == []
