"""Exercise mapped reads over real ERP Iceberg snapshots."""

from uuid import uuid4

import pyarrow as pa
import pytest
from industrialize.ontology.sdk import Ontology

from src.lib.db.installation import prepare_ledger
from src.lib.db.session import get_engine
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)


def publish(client, installation, register, submit, *examples):
    for name in examples:
        submit(register(f"erp/{name}"))
        assert run_once(installation)
    return [{"kind": r["kind"], "name": r["name"], "provided": True} for r in client.get("/ontology/contract-resources").json()]


def test_upgrade_preserves_resource_only_contract(client, installation, register, submit):
    resources = publish(client, installation, register, submit, "quality")
    app = uuid4()
    endpoint = f"/ontology/contracts/{app}"
    saved = client.put(endpoint, json={"revision": 0, "resources": resources}).json()
    with get_engine().begin() as connection:
        connection.exec_driver_sql("ALTER TABLE ontology_contracts DROP COLUMN requirements, DROP COLUMN bindings")
    for _ in range(2):
        prepare_ledger(get_engine(), installation)
        assert client.get(endpoint).json() == saved
        assert client.get(f"/applications/{app}/ontology/inputs").json() == []


def test_mapped_reads(client, installation, register, submit):
    resources = publish(client, installation, register, submit, "quality")
    app = uuid4()
    endpoint = f"/ontology/contracts/{app}"
    root = f"/applications/{app}/ontology"
    alias = "quality.totals@1"
    url = f"{root}/publications/{alias}"
    fields = {"plant": {"type": "string"}, "failures": {"type": "int", "unit": "inspections", "grain": "inspections"}}
    dataset = {"name": "totals", "kind": "dataset", "key": ["plant"], "fields": fields}
    capability = {"name": "quality", "version": 1, "title": "Quality", "inputs": [dataset, {**dataset, "name": "extra", "required": False}]}
    requirements = {"capabilities": [capability, {**capability, "name": "other"}]}
    binding = {"capability": "quality", "version": 1, "input": "totals", "resource": "failures_by_site@1"}
    body = {"revision": 0, "resources": resources, "requirements": requirements, "bindings": [binding]}
    for column in ["failed_checks", "checks_with_open_work", "site", "absent"]:
        binding["fields"] = {"plant": "site", "failures": column}
        result = client.post("/ontology/contracts/evaluate", json=body)
        assert result.json()["capabilities"][0]["inputs"][0]["status"] == "incompatible"
        assert client.put(endpoint, json=body).status_code == 422
    binding["fields"]["failures"] = "failed_inspections"
    for invalid in [[binding, binding], [{**binding, "version": 2}], [{**binding, "input": "unknown"}]]:
        assert client.put(endpoint, json={**body, "bindings": invalid}).status_code == 422
    assert client.put(endpoint, json={**body, "resources": []}).status_code == 422
    assert client.get(endpoint).json() is None
    result = client.put(endpoint, json=body)
    assert result.is_success, result.text
    assert client.put(endpoint, json={"revision": 1, "resources": resources}).status_code == 409
    assert (
        client.put(
            endpoint, json={**body, "revision": 1, "bindings": [], "requirements": {"capabilities": [{**capability, "inputs": [dataset]}]}}
        ).status_code
        == 422
    )
    ready, other = client.get(root + "/inputs").json()
    assert ready["ready"] and not other["ready"]
    assert [s["status"] for s in ready["inputs"]] == ["bound", "optional"]
    sdk = Ontology(f"http://testserver/applications/{app}", client=client)
    source, projected = sdk.datasets()
    assert projected.pipeline == alias and projected.output.key == ["plant"]
    assert set(projected.measures) == {"failures"}
    assert projected.run_id == source.run_id
    assert [status.ready for status in sdk.inputs.capabilities()] == [True, False]
    rows = sdk.inputs.publication(alias).query().rows
    assert rows and set(rows[0]) == set(fields)
    pin = {"run_id": source.run_id}
    plant = rows[0]["plant"]
    queries = {
        "groups": {"group_by": ["plant"], "aggregates": {"site": {"op": "sum", "field": "failures"}}, "equals": {"plant": plant}},
        "count": {"aggregates": {"n": {"op": "count"}}},
    }
    batch = client.post(url + "/batch", json={**pin, "queries": queries}).json()
    assert batch["groups"]["rows"] == [{"plant": plant, "site": rows[0]["failures"]}]
    assert batch["count"]["rows"] == [{"n": len(rows)}]
    extract = client.post(url + "/extract", json={**pin, "fields": ["failures"], "filters": [{"field": "plant", "op": "eq", "value": plant}]})
    assert pa.ipc.open_stream(extract.content).read_all().to_pylist() == [{"failures": rows[0]["failures"]}]
    for bad in [{"fields": ["site"]}, {"equals": {"failed_checks": 1}}, {"aggregates": {"n": {"op": "max", "field": "site"}}}]:
        assert client.post(url + "/query", json=bad).status_code == 422
    assert client.post(url.replace(str(app), str(uuid4())) + "/query", json=pin).status_code == 404
    assert client.put(endpoint, json={**body, "revision": 1, "bindings": []}).is_success
    assert client.post(url + "/query", json=pin).status_code == 404
    assert len(sdk.datasets()) == 1


def test_bound_objects_and_links(client, installation, register, submit):
    resources = publish(client, installation, register, submit, "lots", "gauges", "lot_gauges")
    app = uuid4()
    endpoint = f"/ontology/contracts/{app}"
    root = f"/applications/{app}/ontology/inputs/inspect."
    obj = {"kind": "object", "fields": {"ref": {"type": "string"}, "label": {"type": "string"}}}
    link = {"name": "tools", "kind": "link", "source": "subject", "target": "tool", "cardinality": "many_to_many"}
    inputs = [link, {**obj, "name": "subject", "interface": "Inspectable@1"}, {**obj, "name": "tool", "interface": "Gauge@1"}]
    capability = {"name": "inspect", "version": 2, "title": "Inspection", "inputs": inputs}
    bindings = [
        {"capability": "inspect", "version": 2, "input": name, "resource": resource, "fields": fields}
        for name, resource, fields in [
            ("subject", "ProductionLot", {"ref": "ref", "label": "label"}),
            ("tool", "Gauge", {"ref": "ref", "label": "instrument"}),
            ("tools", "InspectedWith", {}),
        ]
    ]
    body = {"revision": 0, "resources": resources, "requirements": {"capabilities": [capability]}, "bindings": bindings}
    for invalid in [{"source": "tool"}, {"cardinality": "one_to_one"}, {"source": "absent"}]:
        inputs[0] = {**link, **invalid}
        assert client.put(endpoint, json=body).status_code == 422
    inputs[0] = link
    response = client.put(endpoint, json=body)
    assert response.is_success, response.text
    assert client.get(root + "subject@2/objects/LOT-8000").json()["object_type"] == "inspect.subject@2"
    assert client.get(root + "subject@1/objects/LOT-8000").status_code == 404
    item = client.get(root + "tools@2/links/LOT-8000?limit=1").json()["items"][0]
    assert item["object_type"] == "inspect.tool@2" and item["properties"] == {}
    original = client.get("/ontology/objects/Gauge/" + item["ref"]).json()
    assert item["label"] == original["properties"]["instrument"]
    reverse = client.get(root + "tools@2/links/" + item["ref"] + "?reverse=true").json()
    assert reverse["items"][0]["object_type"] == "inspect.subject@2"
    with Ontology("http://testserver", application_id=app, client=client) as sdk:
        assert sdk.inputs.get_object("inspect.subject@2", "LOT-8000").ref == "LOT-8000"
        tools = sdk.inputs.linked_objects("inspect.tools@2", "LOT-8000", limit=1)
        assert tools.items[0].label == item["label"]
        assert sdk.inputs.linked_objects("inspect.tools@2", item["ref"], reverse=True).items[0].object_type == "inspect.subject@2"
