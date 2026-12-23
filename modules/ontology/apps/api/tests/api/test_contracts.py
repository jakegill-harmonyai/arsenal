"""Contract management runs against the real publication inventory."""

from uuid import uuid4

import pytest

from src.worker import run_once


def test_empty_selection_and_conflicts(client):
    endpoint = f"/ontology/contracts/{uuid4()}"
    empty = {"revision": 0, "resources": []}
    assert client.get(endpoint).json() is None
    assert client.put(endpoint, json=empty).json()["revision"] == 1
    assert client.put(endpoint, json=empty).status_code == 409
    assert client.put(endpoint, json={**empty, "revision": 1}).json()["revision"] == 2
    assert client.put(endpoint, json={**empty, "revision": 1}).status_code == 409
    assert client.get(endpoint).json()["revision"] == 2


@pytest.mark.parametrize("client", ["erp"], indirect=True)
def test_curate_publications_without_changing_them(client, register, submit, installation):
    endpoint = f"/ontology/contracts/{uuid4()}"
    other = f"/ontology/contracts/{uuid4()}"
    assert client.get("/ontology/contract-resources").json() == []
    for example in ["lots", "gauges", "lot_gauges", "quality"]:
        submit(register(f"erp/{example}"))
        assert run_once(installation)
    inventory = client.get("/ontology/contract-resources").json()
    assert ("link", "InspectedWith") in {(r["kind"], r["name"]) for r in inventory}
    assert [r["name"] for r in inventory if r["kind"] == "dataset"] == ["failures_by_site@1"]
    link = {"kind": "link", "name": "InspectedWith", "provided": True}
    lot = {"kind": "object", "name": "ProductionLot", "provided": True}
    gauge = {"kind": "object", "name": "Gauge", "provided": True}
    dataset = {"kind": "dataset", "name": "failures_by_site@1", "provided": False}
    proposal = {"revision": 0, "resources": [link, lot, gauge, dataset]}
    assert client.post("/ontology/contracts/validate", json=proposal).status_code == 204
    assert client.get(endpoint).json() is None
    saved = client.put(endpoint, json=proposal)
    assert saved.status_code == 200, saved.text
    assert client.get("/ontology/contracts").json() == [saved.json()]
    assert client.get(other).json() is None
    for bad in [[link, lot], [link, lot, {**gauge, "provided": False}], [lot, lot], [{**dataset, "name": "missing"}]]:
        response = client.put(endpoint, json={"revision": 1, "resources": bad})
        assert response.status_code == 422
        assert client.get(endpoint).json() == saved.json()
    assert client.put(other, json=proposal).is_success
    assert client.put(endpoint, json={"revision": 1, "resources": []}).is_success
    assert client.get(other).json()["resources"] == saved.json()["resources"]
    assert all(bool(r["definition"]) == r["provided"] for r in saved.json()["resources"])
    assert client.get("/ontology/contract-resources").json() == inventory
