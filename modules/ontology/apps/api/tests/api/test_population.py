"""End-to-end managed pipelines against real PostgreSQL and Iceberg."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.lib.installation import Installation
from src.main import app
from src.worker import run_once

M = "/ontology/management"
D = M + "/pipeline-drafts"
C = M + "/changes"
B = "/ontology/bindings"
R = "/ontology/runs"
SPEC = {
    "name": "lots",
    "inputs": {"lots": {"fields": {"number": "string", "label": "string", "units": "int"}, "key": ["number"]}},
    "steps": [{"id": "selected", "operation": "project", "input": "lots", "fields": ["number", "label", "units"]}],
    "output": {"step": "selected", "key": ["number"]},
}
COLUMNS = {"number": "lot_no", "label": "lot_label", "units": "units"}
pytestmark = pytest.mark.parametrize("client", ["empty"], indirect=True)


def ok(response):
    assert response.is_success, response.text
    return response.json()


def check(client, path):
    report = ok(client.post(path + "/validate"))
    assert report["issues"] == [], report
    return {k: report[k] for k in ("version", "review_token")}


def finalize(client, spec=SPEC):
    draft = ok(client.post(D, json=spec))
    path = f"{D}/{draft['id']}"
    body = check(client, path)
    result = ok(client.post(path + "/finalize", json=body))
    assert result == ok(client.post(path + "/finalize", json=body))
    return result["pipeline"]


def bind(client, pipeline, table="raw.erp_lots", columns=COLUMNS):
    body = {"pipeline": pipeline, "sources": {"lots": {"table": table, "columns": columns}}}
    ok(client.post(B + "/preview", json=body | {"input": "lots"}))
    ok(client.post(B + "/validate", json=body))
    return ok(client.post(B, json=body))["id"]


def test_pipeline_lifecycle(client):
    draft = ok(client.post(D, json=SPEC | {"output": {"step": "missing", "key": ["number"]}}))
    path = f"{D}/{draft['id']}"
    bad = ok(client.post(path + "/validate"))
    assert bad["issues"] and not bad["review_token"]
    assert not any(p["id"] == "lots@1" for p in ok(client.get("/ontology/pipelines")))
    update = {"spec": SPEC, "version": 1}
    ok(client.put(path, json=update))
    assert client.put(path, json=update).status_code == 409
    token = check(client, path)
    p = ok(client.post(path + "/finalize", json=token))["pipeline"]
    assert p == "lots@1" and finalize(client) == "lots@2"
    assert client.post(D, json=SPEC | {"query": "SELECT 1"}).status_code == 422
    binding = bind(client, p)
    run = ok(client.post(R, json={"binding_id": binding, "kind": "validation", "request_id": str(uuid4())}))
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"{R}/{run['id']}"))["status"] == "succeeded"
    rows = ok(client.get(f"{R}/{run['id']}/rows"))["rows"]
    assert set(rows[0]) == set(COLUMNS)
    with TestClient(app) as other:
        assert ok(other.get(M + "/pipelines/" + p))["bindings"] == [binding]
        assert ok(other.post(M + "/pipelines/" + p + "/retire"))["retired"]
        assert other.post(R, json={"binding_id": binding, "request_id": str(uuid4())}).status_code == 409
        replay = ok(other.post(f"{R}/{run['id']}/replay", json={"request_id": str(uuid4())}))
        assert run_once(Installation(seed=False))
        assert ok(other.get(f"{R}/{replay['id']}"))["status"] == "succeeded"


PROPERTIES = {"lot_number": {"type": "string"}, "description": {"type": "string"}, "quantity": {"type": "int"}}
LOT = {"implements": "Lot@1", "key": "lot_number", "title": "description", "properties": PROPERTIES}
TYPES = {"interfaces": {"Lot@1": {"properties": PROPERTIES}}, "objects": {"ProductionLot": LOT}}
FIELDS = {"lot_number": "number", "description": "label", "quantity": "units"}
URL = "/ontology/objects/ProductionLot/LOT-8000"


def change(client, edits):
    base = ok(client.get(M + "/model"))["revision"]["id"]
    body = {"base_revision": base, "author": "fde", "summary": "Connect lots", "edits": edits}
    return f"{C}/{ok(client.post(C, json=body))['id']}"


def activate(client, path):
    body = check(client, path)
    result = ok(client.post(path + "/activate", json=body))
    assert result == ok(client.post(path + "/activate", json=body))
    return result["id"]


def queue(client, path):
    body = {"version": 1, "request_id": str(uuid4())}
    runs = ok(client.post(path + "/runs", json=body))
    assert runs == ok(client.post(path + "/runs", json=body))
    for run in runs.values():
        assert run_once(Installation(seed=False))
        result = ok(client.get(f"{R}/{run}"))
        assert result["status"] == "succeeded", result
    return runs


def mapping(binding, fields=FIELDS):
    return {"object_mappings": {"ProductionLot": {"pipeline": "lots@1", "binding_id": binding, "fields": fields}}}


def test_production_lot(client, submit):
    assert ok(client.get(M + "/model"))["definition"]["objects"] == {}
    activate(client, change(client, TYPES))
    assert client.get(URL).status_code == 404
    binding = bind(client, finalize(client))
    for fields in [FIELDS | {"quantity": "missing"}, FIELDS | {"quantity": "label"}, {"quantity": "units"}]:
        bad = change(client, mapping(binding, fields))
        assert ok(client.post(bad + "/validate"))["issues"]
    path = change(client, mapping(binding))
    assert ok(client.post(path + "/validate"))["issues"]
    runs = queue(client, path)
    run = runs["lots@1"]
    assert client.get(URL).status_code == 404
    assert ok(client.get("/ontology/contract-resources")) == []
    assert ok(client.get(M + "/readiness"))["pipelines"]["lots@1"]["publication"] is None
    assert ok(client.post(path + "/validate", json={"run_ids": {"lots@1": run + 1}}))["issues"]
    assert ok(client.post(path + "/validate"))["run_ids"] == runs
    original = ok(client.get(f"{R}/{run}/rows"))["rows"]
    assert set(original[0]) == set(COLUMNS)
    activate(client, path)
    assert ok(client.get(f"{R}/{run}"))["kind"] == "validation"
    status = ok(client.get(M + "/readiness"))["pipelines"]["lots@1"]
    assert status["publication"]["run_id"] == run and status["latest_refresh"] is None
    assert client.post(M + "/pipelines/lots@1/retire").status_code == 409
    with TestClient(app) as other:
        model = ok(other.get(M + "/model"))["definition"]
        assert model["object_mappings"] == mapping(binding)["object_mappings"]
        obj = ok(other.get(URL))
        assert obj["ref"] == "LOT-8000" and "LOT-8000" in obj["label"]
        assert obj["run_id"] == run and obj["interface"] == "Lot@1"
        assert obj["properties"] == {"quantity": 80}
        (resource,) = ok(other.get("/ontology/contract-resources"))
        assert set(resource["columns"]) == {"ref", "label", "quantity"}
        fresh = submit(binding)
        assert run_once(Installation(seed=False))
        assert ok(other.get(URL))["run_id"] == fresh["id"]
        replay = ok(other.post(f"{R}/{run}/replay", json={"request_id": str(uuid4())}))
        assert run_once(Installation(seed=False))
        assert ok(other.get(f"{R}/{replay['id']}/rows"))["rows"] == original
        assert ok(other.get(URL))["run_id"] == fresh["id"]


CONNECTIONS = M + "/connections"
SYNCS = "/ontology/syncs"


def sync(client, source, resource, destination):
    ok(client.post(SYNCS, json={"name": resource, "connection": source, "resource": resource, "destination": destination}))


def upload(client, resource, values):
    result = ok(
        client.post(
            f"{SYNCS}/{resource}/uploads", params={"request_id": str(uuid4())}, content=values, headers={"content-type": "application/octet-stream"}
        )
    )
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"/ontology/sync-runs/{result['id']}"))["status"] == "succeeded"


def test_new_file_and_replacement(client, submit):
    ok(client.post(CONNECTIONS, json={"name": "incoming"}))
    path = CONNECTIONS + "/incoming/resources"
    assert client.post(path, json={"name": "imported", "format": "csv", "path": "local"}).status_code == 422
    resource = ok(client.post(path, json={"name": "imported", "format": "xlsx", "sheet": "Lot export"}))
    assert resource["version"] == 1
    assert client.post(path, json={"name": "imported", "format": "csv"}).status_code == 409
    ok(client.post(path, json={"name": "imported", "format": "csv", "expected_version": 1}))
    sync(client, "incoming", "imported", "raw.imported")
    assert client.post(path + "/imported/retire", json={"version": 2}).status_code == 409
    upload(client, "imported", b"lot_no,lot_label,units,supplier\nLOT-8000,Spring,34,abc\n")
    pipeline = finalize(client)
    first = bind(client, pipeline, "raw.imported")
    proposal = change(client, TYPES | mapping(first))
    candidate = queue(client, proposal)[pipeline]
    upload(client, "imported", b"lot_no,lot_label,units,supplier\nLOT-8000,Spring,49,abc\n")
    activate(client, proposal)
    assert ok(client.get(URL))["properties"] == {"quantity": 34}
    assert ok(client.get(URL))["run_id"] == candidate
    submit(first)
    assert run_once(Installation(seed=False))
    assert ok(client.get(URL))["properties"] == {"quantity": 49}
    replacement = bind(client, pipeline)
    assert client.post(R, json={"binding_id": replacement, "request_id": str(uuid4())}).status_code == 409
    draft = change(client, mapping(replacement))
    queue(client, draft)
    old = check(client, draft)
    submit(first)
    assert run_once(Installation(seed=False))
    assert client.post(draft + "/activate", json=old).status_code == 409
    assert ok(client.get(URL))["properties"] == {"quantity": 49}
    reviewed = queue(client, draft)[pipeline]
    submit(first)
    activate(client, draft)
    assert run_once(Installation(seed=False))
    assert ok(client.get(URL))["run_id"] == reviewed


def test_managed_sql(client, installation, monkeypatch):
    import os

    from sqlalchemy import text

    from ontology.connectors import SQLProfile
    from src.lib.db.session import get_engine

    monkeypatch.setenv("ERP_READ_URL", os.environ["DATABASE_URL"])
    with get_engine().begin() as db:
        schema = db.scalar(text("SELECT current_schema()"))
        db.execute(text("CREATE TABLE incoming_lots (lot_no TEXT, lot_label TEXT, units BIGINT, supplier TEXT)"))
        db.execute(text("INSERT INTO incoming_lots VALUES ('LOT-8000','Spring',34,'private')"))
    installation.sql_profiles["factory"] = SQLProfile(connector="postgresql", url_env="ERP_READ_URL", schema_name=schema)
    assert "ERP_READ_URL" not in client.get(M + "/profiles").text
    assert "incoming_lots" in ok(client.get(M + "/profiles/factory/relations"))
    assert client.post(CONNECTIONS, json={"name": "erp", "profile": "other"}).status_code == 404
    assert client.post(CONNECTIONS, json={"name": "erp", "url_env": "DATABASE_URL"}).status_code == 422
    ok(client.post(CONNECTIONS, json={"name": "erp", "profile": "factory"}))
    path = CONNECTIONS + "/erp/resources"
    assert client.post(path, json={"name": "lots", "relation": "public.unapproved"}).status_code == 422
    ok(client.post(path, json={"name": "lots", "relation": "incoming_lots"}))
    sync(client, "erp", "lots", "raw.incoming")
    run = ok(client.post(SYNCS + "/lots/runs", json={"request_id": str(uuid4())}))
    assert run_once(installation)
    assert ok(client.get(f"/ontology/sync-runs/{run['id']}"))["status"] == "succeeded"
    binding = bind(client, finalize(client), "raw.incoming")
    proposal = change(client, TYPES | mapping(binding))
    result = ok(client.post(proposal + "/runs", json={"version": 1, "request_id": str(uuid4())}))
    assert run_once(installation)
    activate(client, proposal)
    assert ok(client.get(URL))["properties"] == {"quantity": 34}
    assert ok(client.get(URL))["run_id"] == result["lots@1"]


def project(client, name, table, key, columns, selected, output_keys, distinct=False):
    spec = {
        "name": name,
        "inputs": {"lots": {"fields": dict.fromkeys(columns, "string"), "key": [key]}},
        "steps": [{"operation": "project", "id": "result", "input": "lots", "fields": selected, "distinct": distinct}],
        "output": {"step": "result", "key": output_keys},
    }
    return bind(client, finalize(client, spec), table, columns)


def test_related_candidates(client):
    lots = bind(client, finalize(client))
    checks = project(
        client,
        "checks",
        "raw.erp_inspections",
        "code",
        {"code": "inspection_no", "lot": "lot_no", "stage": "stage"},
        ["code", "stage", "lot"],
        ["code"],
    )
    gauges = project(
        client,
        "gauges",
        "raw.erp_results",
        "reading",
        {"reading": "reading_no", "device": "gauge_id", "tool": "instrument_type"},
        ["device", "tool"],
        ["device"],
        True,
    )
    spec = {
        "name": "pairs",
        "inputs": {
            "events": {"fields": {"code": "string", "lot": "string"}, "key": ["code"]},
            "readings": {"fields": {"reading": "string", "device": "string", "inspection": "string"}, "key": ["reading"]},
        },
        "steps": [
            {
                "operation": "join",
                "id": "combined",
                "input": "readings",
                "right": "events",
                "match": {"inspection": "code"},
                "columns": {"lot": "lot"},
            },
            {"operation": "project", "input": "combined", "id": "pairs", "fields": ["lot", "device"], "distinct": True},
        ],
        "output": {"step": "pairs", "key": ["lot", "device"]},
    }
    pipeline = finalize(client, spec)
    pairs = ok(
        client.post(
            B,
            json={
                "pipeline": pipeline,
                "sources": {
                    "events": {"table": "raw.erp_inspections", "columns": {"code": "inspection_no", "lot": "lot_no"}},
                    "readings": {
                        "table": "raw.erp_results",
                        "columns": {"reading": "reading_no", "device": "gauge_id", "inspection": "inspection_no"},
                    },
                },
            },
        )
    )["id"]
    props = {"ref": {"type": "string"}, "label": {"type": "string"}}
    edits = {
        "interfaces": TYPES["interfaces"] | {"Check@1": {"properties": props, "roles": {"subject": "Lot@1"}}, "Gauge@1": {"properties": props}},
        "objects": TYPES["objects"]
        | {"Inspection": {"implements": "Check@1", "properties": props}, "Gauge": {"implements": "Gauge@1", "properties": props}},
        "object_mappings": mapping(lots)["object_mappings"]
        | {
            "Inspection": {"pipeline": "checks@1", "binding_id": checks, "fields": {"ref": "code", "label": "stage"}},
            "Gauge": {"pipeline": "gauges@1", "binding_id": gauges, "fields": {"ref": "device", "label": "tool"}},
        },
        "links": {
            "Inspection.subject": {
                "source": "Inspection",
                "target": "ProductionLot",
                "forward": "subject",
                "reverse": "inspections",
                "cardinality": "many_to_one",
            },
            "InspectedWith": {
                "source": "ProductionLot",
                "target": "Gauge",
                "forward": "inspected_with",
                "reverse": "production_lots",
                "cardinality": "many_to_many",
            },
        },
        "link_mappings": {
            "Inspection.subject": {"pipeline": "checks@1", "source_field": "code", "target_field": "lot", "backing": "foreign_key"},
            "InspectedWith": {"pipeline": pipeline, "binding_id": pairs, "source_field": "lot", "target_field": "device", "backing": "join_table"},
        },
    }
    path = change(client, edits)
    parents = queue(client, path)
    assert set(parents) == {"lots@1", "gauges@1"}
    assert client.get(URL).status_code == 404
    children = queue(client, path)
    assert set(children) == {"checks@1", "pairs@1"}
    review = ok(client.post(path + "/validate", json={"run_ids": parents | children}))
    assert not review["issues"]
    activate(client, path)
    with TestClient(app) as reader:
        gauges = ok(reader.get(URL + "/links/inspected_with"))["items"]
        assert [g["ref"] for g in gauges] == [f"G-MCH-C01-{i}" for i in range(1, 4)]
        reverse = ok(reader.get("/ontology/objects/Gauge/G-MCH-C01-1/links/production_lots"))
        assert reverse["items"][0]["ref"] == "LOT-8000"
        inspections = ok(reader.get(URL + "/links/inspections"))["items"]
        assert len(inspections) == 2
        for item in inspections:
            assert item["properties"] == {}
            obj = f"/ontology/objects/Inspection/{item['ref']}"
            assert ok(reader.get(obj + "/relationships/subject")) == ok(reader.get(URL))
            assert ok(reader.get(obj + "/links/subject"))["items"] == [ok(reader.get(URL))]
        replay = ok(reader.post(f"{R}/{children['pairs@1']}/replay", json={"request_id": str(uuid4())}))
        assert run_once(Installation(seed=False))
        assert ok(reader.get(f"{R}/{replay['id']}"))["status"] == "succeeded"

    # The application should still traverse both kinds of links after replacing the lot feed.
    app_id = uuid4()
    selected = [{"name": r["name"], "kind": r["kind"], "provided": True} for r in ok(client.get("/ontology/contract-resources"))]
    ok(client.put(f"/ontology/contracts/{app_id}", json={"revision": 0, "resources": selected}))
    replacement = change(client, mapping(bind(client, "lots@1")))
    assert set(queue(client, replacement)) == {"lots@1"}
    assert set(queue(client, replacement)) == {"checks@1", "pairs@1"}
    activate(client, replacement)
    root = f"/applications/{app_id}/ontology/objects"
    lot = root + "/ProductionLot/LOT-8000"
    assert ok(client.get(lot + "/links/inspected_with"))["items"] == gauges
    linked = ok(client.get(lot + "/links/inspections"))["items"]
    assert len(linked) == 2
    subject = ok(client.get(f"{root}/Inspection/{linked[0]['ref']}/relationships/subject"))
    assert subject == ok(client.get(lot))
    assert ok(client.get(root + "/Gauge/G-MCH-C01-1/links/production_lots"))["items"][0] == subject


def test_standalone_report(client, submit):
    spec = {
        "name": "totals",
        "inputs": SPEC["inputs"],
        "steps": [
            {"operation": "convert", "input": "lots", "id": "clean", "field": "label", "target": "string", "trim": True},
            {"operation": "filter", "input": "clean", "id": "included", "field": "label", "comparison": "ne", "value": "O'Brien"},
            {"operation": "group", "input": "included", "id": "counts", "by": ["units"], "count": "lots_count"},
        ],
        "output": {"step": "counts", "key": ["units"]},
    }
    pipeline = finalize(client, spec)
    run = submit(bind(client, pipeline))
    assert run_once(Installation(seed=False))
    result = ok(client.get(f"{R}/{run['id']}"))
    assert result["status"] == "succeeded", result
    assert ok(client.get(f"{R}/{run['id']}/rows"))["rows"][0]["lots_count"] == 4
    (resource,) = ok(client.get("/ontology/contract-resources"))
    assert resource["kind"] == "dataset" and resource["name"] == "totals@1"
    assert ok(client.get(M + "/model"))["definition"]["objects"] == {}


def test_remapping_requires_fresh_evidence_and_contract_review(client, monkeypatch):
    from src.services.ontology.management import service

    binding = bind(client, finalize(client))
    draft = change(client, TYPES | mapping(binding))
    runs = queue(client, draft)
    proposal = ok(client.get(draft))["proposal"]
    update = proposal | {"version": 1, "summary": "Updated"}
    ok(client.put(draft, json=update))
    assert ok(client.post(draft + "/validate", json={"run_ids": runs}))["issues"]
    new = ok(client.post(draft + "/runs", json={"version": 2, "request_id": str(uuid4())}))
    assert run_once(Installation(seed=False))
    token = check(client, draft)
    promote = service.promote

    def interrupt(session, *args):
        promote(session, *args)
        session.flush()
        raise RuntimeError("test failure before commit")

    with monkeypatch.context() as patch:
        patch.setattr(service, "promote", interrupt)
        with pytest.raises(RuntimeError, match="before commit"):
            client.post(draft + "/activate", json=token)
    assert client.get(URL).status_code == 404
    assert ok(client.get(M + "/model"))["revision"]["id"] == proposal["base_revision"]
    activate(client, draft)
    before = ok(client.get(URL))
    assert before["run_id"] == new["lots@1"]
    replacement = change(client, mapping(bind(client, "lots@1")))
    queue(client, replacement)
    review = check(client, replacement)
    app_id = uuid4()
    contract = {"revision": 0, "resources": [{"kind": "object", "name": "ProductionLot", "provided": True}]}
    ok(client.put(f"/ontology/contracts/{app_id}", json=contract))
    app_url = f"/applications/{app_id}" + URL
    assert ok(client.get(app_url)) == before
    assert client.post(replacement + "/activate", json=review).status_code == 409
    assert ok(client.post(replacement + "/validate"))["affected_applications"] == [str(app_id)]
    assert ok(client.get(app_url)) == before


def test_candidate_rejects_orphan_and_expired_output(client, installation):
    binding = bind(client, finalize(client))
    first = change(client, TYPES | mapping(binding))
    runs = queue(client, first)
    body = check(client, first)
    table = ok(client.get(f"{R}/{runs['lots@1']}"))["output"]["table"]
    installation.catalog.drop_table(table)
    assert client.post(first + "/activate", json=body).status_code == 409
    assert client.get(URL).status_code == 404
    path = change(client, TYPES | mapping(binding))
    queue(client, path)
    activate(client, path)
    bad = project(
        client,
        "bad",
        "raw.erp_inspections",
        "code",
        {"code": "inspection_no", "wrong": "division", "stage": "stage"},
        ["code", "stage", "wrong"],
        ["code"],
    )
    props = {"ref": {"type": "string"}, "label": {"type": "string"}}
    edits = {
        "interfaces": {"Check@1": {"properties": props}},
        "objects": {"Inspection": {"implements": "Check@1", "properties": props}},
        "object_mappings": {"Inspection": {"pipeline": "bad@1", "binding_id": bad, "fields": {"ref": "code", "label": "stage"}}},
        "links": {
            "Inspection.subject": {
                "source": "Inspection",
                "target": "ProductionLot",
                "forward": "subject",
                "reverse": "inspections",
                "cardinality": "many_to_one",
            }
        },
        "link_mappings": {"Inspection.subject": {"pipeline": "bad@1", "source_field": "code", "target_field": "wrong", "backing": "foreign_key"}},
    }
    path = change(client, edits)
    run = ok(client.post(path + "/runs", json={"version": 1, "request_id": str(uuid4())}))["bad@1"]
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"{R}/{run}"))["status"] == "failed"
    review = ok(client.post(path + "/validate"))
    assert not review["review_token"] and "Unknown object reference" in review["issues"][0]
    assert ok(client.get(URL))["properties"] == {"quantity": 80}


def test_retirement_preserves_pinned_model_history(client, submit):
    pipeline = finalize(client)
    binding = bind(client, pipeline)
    path = change(client, TYPES | mapping(binding))
    queue(client, path)
    activate(client, path)
    run = submit(binding)
    assert run_once(Installation(seed=False))
    assert ok(client.get(URL))["run_id"] == run["id"]
    activate(client, change(client, {"object_mappings": {"ProductionLot": None}}))
    assert ok(client.post(M + "/pipelines/" + pipeline + "/retire"))["retired"]
    assert ok(client.post(change(client, mapping(binding)) + "/validate"))["issues"]
    replay = ok(client.post(f"{R}/{run['id']}/replay", json={"request_id": str(uuid4())}))
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"{R}/{replay['id']}"))["status"] == "succeeded"
    assert client.get(URL).status_code == 404


def test_authoring_without_compute_and_binding_default_change(client, installation, submit):
    from ontology.model import Runtimes

    inventory = installation.runtimes
    installation.runtimes = Runtimes(installed={})
    assert ok(client.get("/ontology/runtimes")) == []
    pipeline = finalize(client)
    info = ok(client.get(M + "/pipelines/" + pipeline))
    assert info["definition"]["engines"] == []
    assert "engines" not in info["spec"] and "runtime" not in info["spec"]
    assert info["lineage"]["number"] == ["lots.number"]
    body = {"pipeline": pipeline, "sources": {"lots": {"table": "raw.erp_lots", "columns": COLUMNS}}}
    assert client.post(B, json=body).status_code == 422
    installation.runtimes = inventory
    original = ok(client.post(B, json=body))
    assert original["runtime"] == inventory.selection()
    replacement = next(iter(inventory.installed.keys() - {original["runtime"]}))
    inventory.default = replacement
    assert ok(client.post(B, json=body))["runtime"] == replacement
    assert ok(client.get(M + "/pipelines/" + pipeline))["fingerprint"] == info["fingerprint"]
    run = submit(original["id"])
    assert run["runtime"] == original["runtime"]
    assert run_once(installation)
    replay = ok(client.post(f"{R}/{run['id']}/replay", json={"request_id": str(uuid4()), "runtime": replacement}))
    assert replay["runtime"] == replacement and run_once(installation)
    assert ok(client.get(f"{R}/{replay['id']}"))["status"] == "succeeded"


def test_previous_compiler_preserves_immutable_versions(client, submit):
    from sqlalchemy import update

    from src.lib.db.session import get_engine
    from src.models.ontology.population import PipelineVersion

    pipeline = finalize(client)
    # Fingerprint captured from the original compiler for the exact projection in SPEC.
    old = "7e88bba396a0a87f0901a7827778fe33329b14f3faab395e346f3ea62621cb62"
    with get_engine().begin() as db:
        db.execute(update(PipelineVersion).where(PipelineVersion.name == "lots").values(compiler="duckdb-v1", fingerprint=old))
    assert ok(client.get(M + "/pipelines/" + pipeline))["fingerprint"] == old
    run = submit(bind(client, pipeline))
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"{R}/{run['id']}"))["status"] == "succeeded"
    assert finalize(client) == "lots@2"
    replay = ok(client.post(f"{R}/{run['id']}/replay", json={"request_id": str(uuid4())}))
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"{R}/{replay['id']}"))["status"] == "succeeded"


def _feed(client, name, label, key="LOT-8000", columns=COLUMNS):
    ok(client.post(f"{CONNECTIONS}/erp/resources", json={"name": name, "format": "csv"}))
    sync(client, "erp", name, f"raw.{name}")
    upload(client, name, f"{','.join(columns.values())}\n{key},{label},52\n".encode())


def _live_lots(client):
    ok(client.post(CONNECTIONS, json={"name": "erp"}))
    _feed(client, "dynamics", "Original")
    pipeline = finalize(client)
    first = bind(client, pipeline, "raw.dynamics")
    original = change(client, TYPES | mapping(first))
    queue(client, original)
    revision = activate(client, original)
    app = uuid4()
    endpoint = f"/ontology/contracts/{app}"
    alias = f"/applications/{app}/ontology/inputs/plan.order@1/objects/LOT-8000"
    fields = {"ref": {"type": "string"}, "label": {"type": "string"}, "quantity": {"type": "int"}}
    item = {"kind": "object", "name": "order", "interface": "Lot@1", "fields": fields}
    capability = {"name": "plan", "version": 1, "title": "Planning", "inputs": [item]}
    body = {
        "revision": 0,
        "resources": [{"name": "ProductionLot", "kind": "object", "provided": True}],
        "requirements": {"capabilities": [capability]},
        "bindings": [{"capability": "plan", "version": 1, "input": "order", "resource": "ProductionLot", "fields": {k: k for k in fields}}],
    }
    saved = ok(client.put(endpoint, json=body))
    return first, revision, endpoint, alias, saved


def _policy(client, pipeline, binding, revision=0, interval=300):
    body = {
        "expected_revision": revision,
        "binding_id": binding,
        "enabled": True,
        "mode": "interval",
        "interval_seconds": interval,
        "max_input_age_seconds": {"raw.dynamics": 3600},
    }
    return ok(client.put("/ontology/refresh-policies/" + pipeline, json=body))


def _schedules(client):
    return {row["pipeline"]: row for row in ok(client.get("/ontology/refresh-policies"))}


@pytest.mark.parametrize("new_pipeline", [False, True])
def test_live_changeover_and_exact_restore(client, submit, new_pipeline):
    first, base, endpoint, alias, saved = _live_lots(client)
    # The publication to restore may be a later refresh, not the original validation.
    upload(client, "dynamics", b"lot_no,lot_label,units\nLOT-8000,Refreshed,70\n")
    live = submit(first)
    assert run_once(Installation(seed=False))
    policy = _policy(client, "lots@1", first)
    columns = {"number": "charg", "label": "maktx", "units": "menge"}
    _feed(client, "sap", "New", columns=columns)
    target = finalize(client, SPEC | {"name": "sap_lots"}) if new_pipeline else "lots@1"
    replacement = bind(client, target, "raw.sap", columns)
    edits = mapping(replacement)
    edits["object_mappings"]["ProductionLot"]["pipeline"] = target
    path = change(client, edits)
    candidate = queue(client, path)[target]
    review = ok(client.post(path + "/validate"))
    assert not review["issues"], review
    assert review["identity_checks"] == [
        {"object_type": "ProductionLot", "previous_run": live["id"], "replacement_run": candidate, "existing": 1, "missing": 0}
    ]
    assert review["contract_migrations"][0]["revision"] == 1
    assert review["policy_migrations"][0]["max_input_age_seconds"] == {"raw.sap": 3600}
    assert ok(client.get(alias))["run_id"] == live["id"]
    assert ok(client.get(endpoint)) == saved
    assert _schedules(client)["lots@1"] == policy

    current = activate(client, path)
    assert ok(client.get(alias))["label"] == "New"
    assert ok(client.get(alias))["run_id"] == candidate
    assert client.post(R, json={"binding_id": first, "request_id": str(uuid4())}).status_code == 409
    moved = ok(client.get(endpoint))
    assert moved["revision"] == 2 and moved["resources"] != saved["resources"]
    assert moved["bindings"] == saved["bindings"] and moved["requirements"] == saved["requirements"]
    policies = _schedules(client)
    assert policies[target]["enabled"] and policies[target]["binding_id"] == replacement
    assert policies[target]["next_due"] == policy["next_due"]
    assert policies[target]["max_input_age_seconds"] == {"raw.sap": 3600}
    if new_pipeline:
        assert not policies["lots@1"]["enabled"]
    assert ok(client.get(M + "/readiness"))["applications"][0]["capabilities"][0]["usable"]
    upload(client, "dynamics", b"lot_no,lot_label,units\nLOT-8000,DoNotPublish,95\n")
    proposal = {"author": "fde", "summary": "Restore previous source", "base_revision": current, "restore_revision": base}
    restore = f"{C}/{ok(client.post(C, json=proposal))['id']}"
    review = ok(client.post(restore + "/validate"))
    assert not review["issues"], review
    assert review["retained_runs"] == {"lots@1": live["id"]}
    comparison = ok(client.post(restore + "/compare", json={"version": 1, "object_type": "ProductionLot"}))
    assert comparison["previous_run"] == candidate and comparison["replacement_run"] == live["id"]
    assert comparison["examples"][0]["after"] == {"description": "Refreshed", "quantity": 70}
    activate(client, restore)
    obj = ok(client.get(alias))
    assert obj["run_id"] == live["id"] and obj["label"] == "Refreshed"
    assert ok(client.get(endpoint))["revision"] == 3
    schedule = _schedules(client)["lots@1"]
    assert schedule["enabled"] and schedule["binding_id"] == first
    assert schedule["next_due"] == policy["next_due"]


def test_changeover_blocks_lost_keys_even_with_same_record_count(client):
    _first, _, endpoint, alias, saved = _live_lots(client)
    _feed(client, "sap", "Wrong", key="LOT-OTHER")
    draft = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    queue(client, draft)
    review = ok(client.post(draft + "/validate"))
    assert not review["review_token"] and review["identity_checks"][0]["missing"] == 1
    assert "existing object keys" in review["issues"][0]
    assert ok(client.get(alias))["label"] == "Original"
    assert ok(client.get(endpoint)) == saved


def test_changeover_rechecks_contract_policy_and_transaction(client, monkeypatch):
    from src.services.ontology.management.schedules import SchedulePlan

    first, _, endpoint, alias, saved = _live_lots(client)
    _feed(client, "sap", "New")
    _policy(client, "lots@1", first)
    draft = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    queue(client, draft)
    old = check(client, draft)
    body = {k: saved[k] for k in ("revision", "resources", "requirements", "bindings")}
    saved = ok(client.put(endpoint, json=body))
    assert client.post(draft + "/activate", json=old).status_code == 409
    old = check(client, draft)
    policy = _policy(client, "lots@1", first, 1, 900)
    assert client.post(draft + "/activate", json=old).status_code == 409
    approved = check(client, draft)
    apply = SchedulePlan.apply

    def fail(plan, candidates):
        apply(plan, candidates)
        candidates.session.flush()
        raise RuntimeError("interrupted after policy transfer")

    with monkeypatch.context() as patch:
        patch.setattr(SchedulePlan, "apply", fail)
        with pytest.raises(RuntimeError, match="interrupted"):
            client.post(draft + "/activate", json=approved)
    assert ok(client.get(endpoint)) == saved
    assert ok(client.get(alias))["label"] == "Original"
    assert _schedules(client)["lots@1"] == policy
    assert ok(client.get(draft))["state"] == "draft"
    activate(client, draft)
    assert ok(client.get(alias))["label"] == "New"


def test_changeover_rechecks_freshness_and_live_compatibility(client):
    from src.lib.db.session import get_engine

    _, _, endpoint, alias, saved = _live_lots(client)
    body = {k: saved[k] for k in ("revision", "resources", "requirements", "bindings")}
    body["requirements"]["capabilities"][0]["version"] = 2
    body["bindings"][0]["version"] = 2
    body["requirements"]["capabilities"][0]["inputs"][0]["max_source_age_seconds"] = 300
    saved = ok(client.put(endpoint, json=body))
    alias = alias.replace("order@1", "order@2")
    _feed(client, "sap", "New")
    draft = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    queue(client, draft)
    approved = check(client, draft)
    with get_engine().begin() as db:
        db.exec_driver_sql("""
            UPDATE ontology_sync_runs SET finished_at = now() - interval '1 hour'
            WHERE sync_id = (SELECT id FROM ontology_syncs WHERE destination = 'raw.sap')
        """)
    conflict = client.post(draft + "/activate", json=approved)
    assert conflict.status_code == 409 and "plan.order@2" in conflict.text and "raw.sap" in conflict.text
    assert ok(client.get(alias))["label"] == "Original"
    removal = change(client, {"object_mappings": {"ProductionLot": None}})
    result = ok(client.post(removal + "/validate"))
    assert result["issues"] and result["review_token"] is None
    assert ok(client.get(endpoint)) == saved


def test_changeover_does_not_split_an_inflight_application_read(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from src.services.ontology.contract.service import ContractService

    _, _, _, alias, _ = _live_lots(client)
    _feed(client, "sap", "New")
    path = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    queue(client, path)
    ready, release = Event(), Event()
    original = ContractService.get_contract

    def pause(service, application_id):
        contract = original(service, application_id)
        ready.set()
        assert release.wait(15)
        return contract

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(ContractService, "get_contract", pause)
        pending = pool.submit(client.get, alias)
        try:
            assert ready.wait(10)
            activate(client, path)
        finally:
            release.set()
        assert ok(pending.result())["label"] == "Original"
    assert ok(client.get(alias))["label"] == "New"


def test_compare_object_changeover_by_business_key(client, submit):
    first, base, endpoint, alias, saved = _live_lots(client)
    upload(client, "dynamics", b"lot_no,lot_label,units\nLOT-8000,Spring,52\nLOT-8001,Removed,8\nLOT-8002,Bolt,12\nLOT-8003,Nut,5\n")
    live = submit(first)
    assert run_once(Installation(seed=False))
    ok(client.post(f"{CONNECTIONS}/erp/resources", json={"name": "sap", "format": "csv"}))
    sync(client, "erp", "sap", "raw.sap")
    upload(client, "sap", b"charg,maktx,menge,private_note\nLOT-8003,Nut,5,a\nLOT-8002,Screw,12,b\nLOT-8000,Spring,5200,c\nLOT-8004,Pin,2,d\n")
    fields = {"batch": "string", "caption": "string", "pieces": "int"}
    pipeline = finalize(
        client,
        {
            "name": "sap",
            "inputs": {"lots": {"fields": fields, "key": ["batch"]}},
            "steps": [{"operation": "project", "input": "lots", "id": "selected", "fields": list(fields)}],
            "output": {"step": "selected", "key": ["batch"]},
        },
    )
    binding = bind(client, pipeline, "raw.sap", {"batch": "charg", "caption": "maktx", "pieces": "menge"})
    edits = mapping(binding, {"lot_number": "batch", "description": "caption", "quantity": "pieces"})
    edits["object_mappings"]["ProductionLot"]["pipeline"] = pipeline
    path = change(client, edits)
    request = {"version": 1, "object_type": "ProductionLot"}
    assert client.post(path + "/compare", json=request).status_code == 409
    runs = queue(client, path)
    request["run_ids"] = runs
    report = ok(client.post(path + "/compare", json=request))
    assert report["previous_run"] == live["id"] and report["replacement_run"] == runs[pipeline]
    assert report["base_revision"] == base and report["key"] == "lot_number"
    assert report["evidence"] == {"run_ids": runs, "previous_runs": {"lots@1": live["id"]}}
    assert [report[k] for k in ("added", "removed", "changed", "unchanged")] == [1, 1, 2, 1]
    assert report["properties"] == {
        "description": {"previous_column": "label", "replacement_column": "caption", "changed": 1},
        "quantity": {"previous_column": "units", "replacement_column": "pieces", "changed": 1},
    }
    assert [item["ref"] for item in report["examples"]] == ["LOT-8000", "LOT-8001", "LOT-8002", "LOT-8004", "LOT-8003"]
    modified, removed, renamed, added, same = report["examples"]
    assert modified["changed_properties"] == ["quantity"]
    assert modified["before"] == {"description": "Spring", "quantity": 52}
    assert modified["after"] == {"description": "Spring", "quantity": 5200}
    assert removed["status"] == "removed" and removed["after"] is None
    assert renamed["changed_properties"] == ["description"]
    assert added["status"] == "added" and added["before"] is None
    assert same["status"] == "unchanged" and same["before"] == same["after"]
    refs = ["LOT-8002", "unknown's id", "LOT-8000"]
    selected = ok(client.post(path + "/compare", json=request | {"properties": ["quantity"], "sample_refs": refs}))
    assert [selected[k] for k in ("added", "removed", "changed", "unchanged")] == [1, 1, 1, 2]
    assert selected["unmatched_refs"] == ["unknown's id"]
    assert [row["ref"] for row in selected["examples"]] == ["LOT-8002", "LOT-8000"]
    assert selected["examples"][0]["before"] == {"quantity": 12}
    assert selected["examples"][0]["status"] == "unchanged"
    assert "review_token" not in report
    assert ok(client.post(path + "/validate", json=report["evidence"]))["review_token"] is None
    assert ok(client.get(path))["state"] == "draft"
    assert ok(client.get(alias))["run_id"] == live["id"] and ok(client.get(endpoint)) == saved


def test_compare_changeover_requires_current_evidence(client, submit):
    first, _, _, _, _ = _live_lots(client)
    _feed(client, "sap", "New")
    path = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    runs = queue(client, path)
    url = path + "/compare"
    request = {"version": 1, "object_type": "ProductionLot", "run_ids": runs}
    for body in (
        {"properties": ["units"]},
        {"properties": ["lot_number"]},
        {"properties": ["quantity"] * 2},
        {"sample_refs": list(map(str, range(26)))},
    ):
        assert client.post(url, json=request | body).status_code == 422
    for body in ({"version": 2}, {"run_ids": {"lots@1": ok(client.get(URL))["run_id"]}}, {"run_ids": {"other@1": 1}}):
        assert client.post(url, json=request | body).status_code == 409
    initial = ok(client.post(url, json=request))
    assert initial["changed"] == 1
    upload(client, "sap", b"lot_no,lot_label,units\nLOT-8000,Later,49\n")
    assert ok(client.post(url, json=request)) == initial
    submit(first)
    assert run_once(Installation(seed=False))
    assert client.post(url, json=request).status_code == 409
    new = queue(client, path)
    assert ok(client.post(url, json=request | {"run_ids": new}))["examples"][0]["after"]["quantity"] == 49
    activate(client, path)
    assert client.post(url, json=request | {"run_ids": new}).status_code == 409


def test_compare_across_pipelines_pins_the_live_publication_for_review(client, submit):
    first, _, _, alias, _ = _live_lots(client)
    _feed(client, "sap", "New")
    target = finalize(client, SPEC | {"name": "sap_lots"})
    edits = mapping(bind(client, target, "raw.sap"))
    edits["object_mappings"]["ProductionLot"]["pipeline"] = target
    path = change(client, edits)
    request = {"version": 1, "object_type": "ProductionLot", "run_ids": queue(client, path)}
    report = ok(client.post(path + "/compare", json=request))
    review = ok(client.post(path + "/validate", json=report["evidence"]))
    assert review["review_token"]
    live = submit(first)
    assert run_once(Installation(seed=False))
    assert ok(client.get(alias))["run_id"] == live["id"]
    assert client.post(path + "/activate", json={"version": 1, "review_token": review["review_token"]}).status_code == 409
    stale = ok(client.post(path + "/validate", json=report["evidence"]))
    assert stale["review_token"] is None and "Compare" in stale["issues"][0]
    fresh = ok(client.post(path + "/compare", json=request))
    assert fresh["previous_run"] == live["id"] and fresh["replacement_run"] == report["replacement_run"]
    review = ok(client.post(path + "/validate", json=fresh["evidence"]))
    approved = fresh["evidence"] | {"version": 1, "review_token": review["review_token"]}
    ok(client.post(path + "/activate", json=approved))
    assert ok(client.get(alias))["run_id"] == fresh["replacement_run"]


def test_compare_changeover_counts_nulls_before_limiting_examples(client):
    ok(client.post(CONNECTIONS, json={"name": "erp"}))
    for source, quantities in (("prior", ["", "", "1"]), ("next", ["", "0", ""])):
        ok(client.post(f"{CONNECTIONS}/erp/resources", json={"name": source, "format": "csv"}))
        sync(client, "erp", source, "raw." + source)
        values = ["2"] * 15 + quantities
        rows = [f"LOT-{i:02},Part,{n}\n" for i, n in enumerate(values)]
        upload(client, source, ("lot_no,lot_label,units\n" + "".join(rows)).encode())
    spec = SPEC | {"inputs": {"lots": SPEC["inputs"]["lots"] | {"nullable": ["units"]}}}
    pipeline = finalize(client, spec)
    props = PROPERTIES | {"quantity": {"type": "int", "nullable": True}}
    model = {"interfaces": {"Lot@1": {"properties": props}}, "objects": {"ProductionLot": LOT | {"properties": props}}}
    initial = change(client, model | mapping(bind(client, pipeline, "raw.prior")))
    queue(client, initial)
    activate(client, initial)
    path = change(client, mapping(bind(client, pipeline, "raw.next")))
    queue(client, path)
    request = {"version": 1, "object_type": "ProductionLot", "properties": ["quantity"]}
    report = ok(client.post(path + "/compare", json=request))
    assert report["changed"] == 2 and report["unchanged"] == 16 and len(report["examples"]) == 10
    assert report["properties"]["quantity"]["changed"] == 2
    first, second = report["examples"][:2]
    assert first["ref"] == "LOT-16" and first["before"] == {"quantity": None} and first["after"] == {"quantity": 0}
    assert second["ref"] == "LOT-17" and second["before"] == {"quantity": 1} and second["after"] == {"quantity": None}
    assert ok(client.post(path + "/compare", json=request)) == report
    missing = ok(client.post(path + "/compare", json=request | {"sample_refs": ["other"]}))
    assert missing["examples"] == [] and missing["unmatched_refs"] == ["other"] and missing["changed"] == 2


def test_compare_missing_live_snapshot_returns_conflict(client, installation):
    _, _, endpoint, alias, saved = _live_lots(client)
    current = ok(client.get(alias))["run_id"]
    _feed(client, "sap", "New")
    path = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    request = {"version": 1, "object_type": "ProductionLot", "run_ids": queue(client, path)}
    installation.catalog.drop_table(ok(client.get(f"{R}/{current}"))["output"]["table"])
    unavailable = client.post(path + "/compare", json=request)
    assert unavailable.status_code == 409 and "snapshots" in unavailable.text
    assert ok(client.get(path))["state"] == "draft" and ok(client.get(endpoint)) == saved


def test_changeover_requires_coverage_of_the_candidate_snapshot(client):
    _, _, endpoint, _, saved = _live_lots(client)
    body = {key: saved[key] for key in ("revision", "resources", "requirements", "bindings")}
    capability = body["requirements"]["capabilities"][0]
    capability["version"] = body["bindings"][0]["version"] = 2
    capability["inputs"][0]["max_coverage_age_seconds"] = 3600
    ok(client.put(endpoint, json=body))
    _feed(client, "sap", "Replacement")
    draft = change(client, mapping(bind(client, "lots@1", "raw.sap")))
    queue(client, draft)
    review = ok(client.post(draft + "/validate"))
    assert review["review_token"] is None
    assert any("coverage unavailable or expired for raw.sap" in issue for issue in review["issues"])
    assert ok(client.get(URL))["label"] == "Original"


def test_managed_mapping_gains_an_interface_in_place(client):
    """A live source mapping keeps its publication, policy and Contract when its type gains a guarantee."""
    first, base, endpoint, alias, saved = _live_lots(client)
    before = ok(client.get("/ontology/contract-resources"))
    policy = _policy(client, "lots@1", first)
    edits = {"interfaces": {"Countable@1": {"properties": {"quantity": {"type": "int"}}}}}
    path = change(client, edits | {"objects": {"ProductionLot": LOT | {"implements": ["Countable@1", "Lot@1"]}}})
    report = ok(client.post(path + "/validate"))
    assert report["issues"] == report["contract_migrations"] == report["policy_migrations"] == []
    assert report["run_ids"] == {}
    assert activate(client, path) > base
    [resource] = ok(client.get("/ontology/contract-resources"))
    assert resource["interfaces"] == ["Lot@1", "Countable@1"] and resource["interface"] == "Lot@1"
    assert resource["definition"] == before[0]["definition"]
    assert ok(client.get(endpoint)) == saved and ok(client.get(alias))["label"]
    lot = ok(client.get(URL))
    assert lot["interface"] == "Lot@1" and lot["interfaces"] == ["Lot@1", "Countable@1"]
    assert _schedules(client)["lots@1"]["binding_id"] == policy["binding_id"]
    lost = change(client, {"objects": {"ProductionLot": LOT | {"implements": "Lot@1"}}})
    assert "would disappear or change" in str(ok(client.post(lost + "/validate"))["issues"])
