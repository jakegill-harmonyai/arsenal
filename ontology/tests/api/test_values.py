"""Managed semantic types from revision review to published object and failed replacement."""

from copy import deepcopy
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_population import (
    CONNECTIONS,
    LOT,
    PROPERTIES,
    SPEC,
    TYPES,
    URL,
    D,
    M,
    R,
    _feed,
    activate,
    bind,
    change,
    finalize,
    mapping,
    ok,
    queue,
    upload,
)

from src.lib.installation import Installation
from src.main import app
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["empty"], indirect=True)

MASS = {
    "description": "Measured mass of a finished lot",
    "base_type": "decimal",
    "quantity_kind": "mass",
    "canonical_unit": "kg",
    "constraints": [{"kind": "range", "minimum": 0, "maximum": "10.5"}],
}
VOCABULARY = {
    "quantity_kinds": {"mass": {"canonical_unit": "kg"}},
    "units": {"kg": {"quantity_kind": "mass"}, "g": {"quantity_kind": "mass", "scale": "0.001"}},
    "value_types": {
        "Mass@1": MASS,
        "LotCode@1": {"base_type": "string", "description": "Plant lot code", "constraints": [{"kind": "regex", "pattern": "LOT-[0-9]+"}]},
        "Grade@1": {
            "base_type": "string",
            "description": "Grade",
            "constraints": [{"kind": "length", "minimum": 1}, {"kind": "enum", "values": ["A", "B"]}],
        },
    },
}
PROPS = {"lot_number": {"value_type": "LotCode@1"}, "description": {"value_type": "Grade@1"}, "quantity": {"value_type": "Mass@1"}}
OBJECT = LOT | {"properties": PROPS}
MODEL = VOCABULARY | {"interfaces": {"Lot@1": {"properties": PROPS}}, "objects": {"ProductionLot": OBJECT}}


def weighed_lots():
    spec = deepcopy(SPEC)
    spec["inputs"]["lots"]["units"] = {"units": "g"}
    spec["steps"].append({"operation": "convert_unit", "input": "selected", "id": "normalized", "field": "units", "target": "kg"})
    spec["output"]["step"] = "normalized"
    return spec


def issues(client, edits):
    return ok(client.post(change(client, edits) + "/validate"))["issues"]


def test_vocabulary_review_and_history(client):
    assert issues(client, {"value_types": {"Mass@1": MASS}})
    assert issues(client, VOCABULARY | {"units": {"kg": {"quantity_kind": "mass", "scale": "2"}}})
    activate(client, change(client, MODEL))
    with TestClient(app) as other:
        definition = ok(other.get(M + "/model"))["definition"]
        assert definition["objects"]["ProductionLot"]["properties"]["quantity"]["type"] == "decimal"
        assert definition["interfaces"]["Lot@1"]["properties"]["quantity"]["value_type"] == "Mass@1"
        assert definition["units"]["g"]["scale"] == "0.001"
        assert definition["value_types"]["Grade@1"]["constraints"][1]["values"] == ["A", "B"]
    assert issues(client, {"value_types": {"Mass@1": None}})
    assert issues(client, {"units": {"g": {"quantity_kind": "mass", "scale": "0.01"}}})
    v2 = MASS | {"description": "Gross mass"}
    assert issues(client, {"value_types": {"Mass@1": v2}})
    activate(client, change(client, {"value_types": {"Mass@2": v2}}))
    for ref in ({"type": "int", "value_type": "Mass@1"}, {"value_type": "Mass@2"}, {"type": "decimal"}):
        changed = OBJECT | {"properties": PROPS | {"quantity": ref}}
        assert issues(client, {"objects": {"ProductionLot": changed}})
    activate(client, change(client, {"value_types": {"Mass@2": None}}))
    assert issues(client, {"value_types": {"Mass@2": v2}})


def test_conversion_requires_registered_compatible_units(client):
    spec = weighed_lots()

    def invalid():
        draft = ok(client.post(D, json=spec))
        report = ok(client.post(f"{D}/{draft['id']}/validate"))
        assert report["issues"] and report["review_token"] is None

    invalid()
    activate(client, change(client, MODEL))
    spec["steps"][-1]["target"] = "s"
    invalid()
    spec["steps"][-1] = {"operation": "convert", "input": "selected", "id": "normalized", "field": "units", "target": "decimal"}
    binding = bind(client, finalize(client, spec))
    assert "requires unit kg" in str(issues(client, mapping(binding)))


def test_normalize_publish_and_reject_bad_refresh(client, submit):
    activate(client, change(client, MODEL))
    ok(client.post(CONNECTIONS, json={"name": "erp"}))
    _feed(client, "dynamics", "A")
    pipeline = finalize(client, weighed_lots())
    binding = bind(client, pipeline, "raw.dynamics")
    path = change(client, mapping(binding))
    run = queue(client, path)[pipeline]
    revision = activate(client, path)
    activate(client, change(client, {"units": {"g": None}}))
    assert "g" not in ok(client.get(M + "/model"))["definition"]["units"]
    assert "g" in ok(client.get(f"{M}/revisions/{revision}"))["definition"]["units"]
    draft = ok(client.post(D, json=weighed_lots()))
    assert "Unknown units" in str(ok(client.post(f"{D}/{draft['id']}/validate"))["issues"])
    with TestClient(app) as other:
        obj = ok(other.get(URL))
        assert Decimal(obj["properties"]["quantity"]) == Decimal("0.052")
        definition = ok(other.get(M + "/pipelines/" + pipeline))["definition"]
        assert definition["output"]["units"] == {"units": "kg"}
        (resource,) = ok(other.get("/ontology/contract-resources"))
        column = resource["columns"]["quantity"]
        assert (column["type"], column["value_type"], column["unit"]) == ("decimal", "Mass@1", "kg")
    query = f"/ontology/publications/{pipeline}/query"
    assert len(ok(client.post(query, json={"equals": {"units": "0.052"}}))["rows"]) == 1
    assert not ok(client.post(query, json={"equals": {"units": "0.05"}}))["rows"]
    assert client.post(query, json={"equals": {"units": "0.05200000000000001"}}).status_code == 422
    check_contract(client)
    for label, amount, error in [("A", 12000, "Mass@1 range"), ("C", 120, "Grade@1 enum")]:
        upload(client, "dynamics", f"lot_no,lot_label,units\nLOT-8000,{label},{amount}\n".encode())
        job = submit(binding)
        assert run_once(Installation(seed=False))
        failed = ok(client.get(f"{R}/{job['id']}"))
        assert failed["status"] == "failed" and error in failed["error"], failed
        assert ok(client.get(URL))["run_id"] == run
    replay = ok(client.post(f"{R}/{run}/replay", json={"request_id": str(uuid4())}))
    assert run_once(Installation(seed=False))
    assert ok(client.get(f"{R}/{replay['id']}"))["status"] == "succeeded"
    replay_rows = ok(client.get(f"{R}/{replay['id']}/rows"))["rows"]
    assert Decimal(replay_rows[0]["units"]) == Decimal("0.052")


def check_contract(client):
    fields = {"ref": {"type": "string"}, "label": {"type": "string"}, "quantity": {"type": "decimal", "value_type": "Mass@1", "unit": "kg"}}
    item = {"kind": "object", "name": "order", "interface": "Lot@1", "fields": fields}
    capability = {"name": "plan", "version": 1, "title": "Planning", "inputs": [item]}
    endpoint = f"/ontology/contracts/{uuid4()}"
    body = {
        "revision": 0,
        "resources": [{"name": "ProductionLot", "kind": "object", "provided": True}],
        "requirements": {"capabilities": [capability]},
        "bindings": [{"capability": "plan", "version": 1, "input": "order", "resource": "ProductionLot", "fields": {k: k for k in fields}}],
    }
    for key, value, issue in (("unit", "g", "needs unit g"), ("value_type", "Mass@2", "needs Mass@2")):
        bad = deepcopy(body)
        bad["requirements"]["capabilities"][0]["inputs"][0]["fields"]["quantity"][key] = value
        response = client.put(endpoint, json=bad)
        assert response.status_code == 422 and issue in response.text
    ok(client.put(endpoint, json=body))


def test_type_only_change_revalidates_existing_mapping(client):
    binding = bind(client, finalize(client))
    first = change(client, TYPES | mapping(binding))
    original = queue(client, first)["lots@1"]
    activate(client, first)
    changed = LOT | {"properties": PROPERTIES | {"quantity": {"value_type": "SmallCount@1"}}}
    edits = {
        "objects": {"ProductionLot": changed},
        "value_types": {"SmallCount@1": {"base_type": "int", "description": "Pack of up to ten", "constraints": [{"kind": "range", "maximum": 10}]}},
    }
    path = change(client, edits)
    assert "run the proposed mapping" in str(ok(client.post(path + "/validate"))["issues"])
    run = ok(client.post(path + "/runs", json={"version": 1, "request_id": str(uuid4())}))["lots@1"]
    assert run_once(Installation(seed=False))
    failed = ok(client.get(f"{R}/{run}"))
    assert failed["status"] == "failed" and "ProductionLot.quantity violates SmallCount@1 range" in failed["error"]
    assert ok(client.post(path + "/validate"))["issues"]
    assert ok(client.get(URL))["run_id"] == original
