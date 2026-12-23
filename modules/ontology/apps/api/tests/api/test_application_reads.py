"""A running product discovers and reads only its current selection."""

from time import perf_counter
from uuid import uuid4

import pytest
from industrialize.ontology.sdk import Ontology
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.lib.db.session import get_engine
from src.models.ontology.model import OntologyContract
from src.services.ontology.contract.service import ContractService
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)


def provide(kind, name):
    return {"kind": kind, "name": name, "provided": True}


def save(client, app, resources, revision=0):
    response = client.put(f"/ontology/contracts/{app}", json={"resources": resources, "revision": revision})
    assert response.is_success, response.text
    return response.json()


def publish(installation, register, submit, *examples):
    for example in examples:
        submit(register(f"erp/{example}"))
        assert run_once(installation)


def test_discovery_reads_and_withdrawal(client, installation, register, submit):
    publish(installation, register, submit, "quality", "production")
    analytics, explorer = uuid4(), uuid4()
    first = Ontology(f"http://testserver/applications/{analytics}", client=client)
    second = Ontology(f"http://testserver/applications/{explorer}", client=client)
    failures = provide("dataset", "failures_by_site@1")
    plan = provide("dataset", "production_plan@1")
    assert second.datasets() == []
    save(client, analytics, [failures, plan])
    save(client, explorer, [failures, {**plan, "provided": False}])
    versions = {d.pipeline: d.run_id for d in first.datasets()}
    assert versions.keys() == {failures["name"], plan["name"]}
    assert [d.pipeline for d in second.datasets()] == [failures["name"]]
    url = f"/applications/{explorer}/ontology/publications/production_plan@1"
    pin = {"run_id": versions[plan["name"]]}
    operations = {"query": pin, "batch": {**pin, "queries": {"rows": {"limit": 1}}}, "extract": pin}
    for op, body in operations.items():
        assert client.post(f"{url}/{op}", json=body).status_code == 404
    saved = save(client, explorer, [failures, plan], 1)
    for op, body in operations.items():
        assert client.post(f"{url}/{op}", json=body).is_success
    assert client.post(url + "/query", json={"run_id": versions[failures["name"]]}).status_code == 404
    assert client.get(url).status_code == 404
    assert client.get(f"/applications/{explorer}/ontology/runs/{pin['run_id']}/rows").status_code == 404
    publish(installation, register, submit, "production")
    assert second.publication(plan["name"]).query(limit=1).run_id != pin["run_id"]
    assert second.publication(plan["name"], **pin).query(limit=1).run_id == pin["run_id"]
    assert (
        client.put(
            f"/ontology/contracts/{explorer}", json={"revision": 2, "resources": [{**saved["resources"][0], "definition": "outdated"}]}
        ).status_code
        == 409
    )
    save(client, explorer, [], 2)
    assert second.datasets() == []
    for op, body in operations.items():
        assert client.post(f"{url}/{op}", json=body).status_code == 404
    assert first.publication(plan["name"], **pin).query(limit=1).rows


def test_link_visibility_and_redaction(client, installation, register, submit):
    publish(installation, register, submit, "lots", "observations", "gauges", "lot_gauges")
    app = uuid4()
    root = f"/applications/{app}/ontology"
    sdk = Ontology(f"http://testserver/applications/{app}", client=client)
    objects = [provide("object", name) for name in ("Inspection", "ProductionLot", "Gauge")]
    links = [provide("link", name) for name in ("Inspection.subject", "InspectedWith")]
    save(client, app, objects + links)
    assert sdk.datasets() == []
    assert len(sdk.link_types()) == 2
    assert client.post(root + "/publications/observations@1/query", json={}).status_code == 404
    inspection = sdk.linked_objects("ProductionLot", "LOT-8000", "inspections").items[0]
    assert inspection.properties["subject_ref"] == "LOT-8000"
    assert sdk.related_object("Inspection", inspection.ref, "subject").ref == "LOT-8000"
    page = sdk.linked_objects("Gauge", "G-MCH-C01-1", "production_lots", limit=1)
    assert page.next_cursor
    save(client, app, objects, 1)
    assert not sdk.link_types()
    assert client.get(root + "/object-types").json()["Inspection"]["targets"] == {}
    obj = sdk.get_object("Inspection", inspection.ref)
    assert obj.relationships == {} and "subject_ref" not in obj.properties
    assert client.get(f"{root}/objects/Inspection/{inspection.ref}/relationships/subject").status_code == 404
    assert client.get(root + "/objects/ProductionLot/LOT-8000/links/inspections").status_code == 404
    assert client.get(root + "/objects/Gauge/G-MCH-C01-1/links/production_lots", params={"cursor": page.next_cursor}).status_code == 404
    save(client, app, [], 2)
    assert client.get(f"{root}/objects/Inspection/{inspection.ref}").status_code == 404


def test_definition_review_and_store_outage(client, installation, register, submit, monkeypatch):
    publish(installation, register, submit, "quality")
    app = uuid4()
    dataset = provide("dataset", "failures_by_site@1")
    save(client, app, [dataset])
    url = f"/applications/{app}/ontology/publications"
    with Session(get_engine()) as session:
        row = session.get(OntologyContract, (installation.name, app))
        row.resources = [dataset]
        session.commit()
    assert client.get(url).json() == []
    save(client, app, [dataset], 1)
    assert len(client.get(url).json()) == 1

    def outage(*args):
        raise OperationalError("contract lookup", {}, Exception())

    monkeypatch.setattr(ContractService, "get_contract", outage)
    assert client.get(url).status_code == 503


def test_new_versions_and_reused_definitions_require_review(client, installation, register, submit):
    app = uuid4()
    first = "production_plan@1"
    original = register("erp/production")
    old_run = submit(original)
    assert run_once(installation)
    saved = save(client, app, [provide("dataset", first)])
    root = f"/applications/{app}/ontology/publications"
    definition = installation.pipeline_definitions[first]
    second = definition.model_copy(update={"version": 2})
    installation.pipeline_definitions[second.identifier] = second
    sources = client.get(f"/ontology/bindings/{original}").json()["sources"]
    binding = client.post("/ontology/bindings", json={"pipeline": second.identifier, "sources": sources})
    assert binding.status_code == 201, binding.text
    submit(binding.json()["id"])
    assert run_once(installation)
    assert {d["pipeline"] for d in client.get("/ontology/publications").json()} == {first, second.identifier}
    assert [d["pipeline"] for d in client.get(root).json()] == [first]
    assert client.post(f"{root}/{second.identifier}/query", json={}).status_code == 404

    # Simulate a definition being replaced under the same version.
    changes = {key: m.model_copy(update={"unit": "boxes"}) for key, m in definition.measures.items()}
    assert changes
    installation.pipeline_definitions[first] = definition.model_copy(update={"measures": changes})
    publish(installation, register, submit, "production")
    assert client.get(root).json() == []
    response = client.put(f"/ontology/contracts/{app}", json={"revision": 1, "resources": saved["resources"]})
    assert response.status_code == 409
    revised = next(r for r in client.get("/ontology/contract-resources").json() if r["name"] == first)
    save(client, app, [{**provide("dataset", first), "definition": revised["definition"]}], 1)
    assert client.post(f"{root}/{first}/query", json={}).is_success
    assert client.post(f"{root}/{first}/query", json={"run_id": old_run["id"]}).status_code == 404


def test_catalog_lookup_count(client, installation, register, submit):
    publish(installation, register, submit, "lots", "observations", "gauges", "lot_gauges", "quality", "production")
    resources = [provide(r["kind"], r["name"]) for r in client.get("/ontology/contract-resources").json()]
    assert len(resources) == 7
    engine = get_engine()

    def measure(path):
        queries = []

        def count(_connection, _cursor, statement, *_args):
            if statement.lstrip().upper().startswith("SELECT"):
                queries.append(statement)

        event.listen(engine, "before_cursor_execute", count)
        try:
            start = perf_counter()
            assert client.get(path).is_success
            print(path, len(queries), "queries", round(1000 * (perf_counter() - start), 2), "ms")
            return len(queries)
        finally:
            event.remove(engine, "before_cursor_execute", count)

    baseline = measure("/ontology/publications")
    counts = []
    for choices in [resources[:1], resources]:
        app = uuid4()
        save(client, app, choices)
        counts.append(measure(f"/applications/{app}/ontology/publications"))
    assert counts == [baseline + 1, baseline + 1]
