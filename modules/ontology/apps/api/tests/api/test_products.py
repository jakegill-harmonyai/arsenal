'''HTTP product reads against real PostgreSQL metadata and synthetic Iceberg publications.'''

from uuid import uuid4

import httpx
import pyarrow as pa
import pytest
from ontology_sdk import Ontology

from src.services.ontology.publication import reader
from src.worker import run_once

PUBLICATIONS = "/ontology/publications"
SITES = f"{PUBLICATIONS}/failures_by_site@1"
WORK = {"open_checks": {"op": "sum", "field": "checks_with_open_work"}}


def test_published_datasets_and_dashboard(client, register, submit, installation):
    assert client.get(PUBLICATIONS).json() == []
    first = submit(register())["id"]
    assert client.get(PUBLICATIONS).json() == []
    assert run_once(installation)
    datasets = client.get(PUBLICATIONS)
    assert datasets.status_code == 200, datasets.text
    [dataset] = datasets.json()
    assert dataset["run_id"] == first
    assert dataset["output"]["key"] == ["site"]
    assert dataset["measures"]["failed_checks"]["grain"] == "checks"
    assert dataset["snapshot_id"] == client.get(SITES).json()["output"]["snapshot_id"]
    assert "query" not in dataset and "inputs" not in dataset and "sources" not in dataset
    assert client.get("/ontology/publications/unknown").status_code == 404
    charts = {
        "totals": {
            "aggregates": {
                **WORK,
                "sites": {"op": "count"},
                "checks": {"op": "sum", "field": "failed_checks"},
                "locations": {"op": "count_distinct", "field": "site"},
            }
        },
        "by_site": {"group_by": ["site"], "aggregates": WORK, "limit": 1},
        "detail": {"fields": ["site"], "filters": [{"field": "failed_checks", "op": "gt", "value": 1}]},
    }
    result = client.post(f"{SITES}/batch", json={"queries": charts})
    assert result.status_code == 200, result.text
    rows = result.json()
    assert {r["run_id"] for r in rows.values()} == {first}
    assert rows["totals"]["rows"] == [{"sites": 2, "locations": 2, "checks": 3, "open_checks": 1}]
    assert rows["by_site"]["rows"] == [{"site": "North", "open_checks": 1}]
    assert rows["by_site"]["truncated"]
    assert rows["detail"]["rows"] == [{"site": "North"}]


def test_reproducible_queries_and_extracts(client, register, submit, installation, monkeypatch):
    binding_id = register()
    first = submit(binding_id)["id"]
    assert run_once(installation)
    snapshot_id = client.get(SITES).json()["output"]["snapshot_id"]
    orders = installation.catalog.load_table("raw.work_orders")
    orders.overwrite(orders.scan().to_arrow().set_column(2, "is_open", pa.array([False] * 3)))
    later = submit(binding_id)["id"]
    assert run_once(installation)
    assert [item["run_id"] for item in client.get(PUBLICATIONS).json()] == [later]
    assert client.post(f"{SITES}/query", json={"aggregates": WORK}).json()["rows"] == [{"open_checks": 0}]
    pinned = {"run_id": first, "equals": {"site": "North"}}
    assert client.post(f"{SITES}/query", json={**pinned, "aggregates": WORK}).json()["rows"] == [{"open_checks": 1}]
    extract = client.post(f"{SITES}/extract", json={**pinned, "fields": ["checks_with_open_work", "site"]})
    assert extract.status_code == 200, extract.text
    assert extract.headers["x-ontology-run-id"] == str(first)
    assert extract.headers["x-ontology-snapshot-id"] == snapshot_id
    assert extract.headers["cache-control"] == "no-store"
    table = pa.ipc.open_stream(extract.content).read_all()
    assert table.column_names == ["checks_with_open_work", "site"]
    assert table.to_pylist() == [{"site": "North", "checks_with_open_work": 1}]
    empty = client.post(f"{SITES}/extract", json={"equals": {"site": "unknown"}})
    assert pa.ipc.open_stream(empty.content).read_all().num_rows == 0
    assert client.post(f"{SITES}/extract", json={"limit": 1}).status_code == 413
    monkeypatch.setattr(reader, "MAX_EXTRACT_BYTES", 10)
    assert client.post(f"{SITES}/extract", json={}).status_code == 413
    installation.catalog.drop_table(client.get(f"/ontology/runs/{first}").json()["output"]["table"])
    assert client.post(f"{SITES}/query", json=pinned).status_code == 409
    assert client.post(f"{SITES}/query", json={}).json()["run_id"] == later


def test_no_unpublished_or_mismatched_run(client, register, submit, installation):
    binding = register()
    valid = submit(binding)["id"]
    assert run_once(installation)
    wrong_pipeline = submit(register("vehicles"))["id"]
    assert run_once(installation)
    validation = client.post("/ontology/runs", json={"binding_id": binding, "kind": "validation", "request_id": str(uuid4())}).json()["id"]
    assert run_once(installation)
    replay = client.post(f"/ontology/runs/{valid}/replay", json={"request_id": str(uuid4())}).json()["id"]
    assert run_once(installation)
    pending = submit(binding)["id"]
    for run_id in [pending, wrong_pipeline, validation, replay, 999999]:
        for op, params in [("query", {}), ("batch", {"queries": {"one": {}}}), ("extract", {})]:
            assert client.post(f"{SITES}/{op}", json={"run_id": run_id, **params}).status_code == 404
    assert client.post(f"{SITES}/query", json={}).json()["run_id"] == valid


@pytest.mark.parametrize("client", ["manufacturer"], indirect=True)
def test_unavailable_measure(client, register, submit, installation):
    submit(register("manufacturer"))
    assert run_once(installation)
    missing = client.post(f"{SITES}/query", json={"aggregates": WORK})
    assert missing.json()["rows"] == [{"open_checks": None}]


def test_typed_queries_and_bounds(client, register, submit, installation):
    submit(register())
    assert run_once(installation)
    for body in [
        {"run_id": 0},
        {"run_id": 2**31},
        {"fields": ["site", "site"]},
        {"group_by": ["site"]},
        {"aggregates": WORK, "fields": ["site"]},
        {"group_by": ["failed_checks"], "aggregates": WORK},
        {"group_by": ["site"], "aggregates": {"site": {"op": "count"}}},
        {"aggregates": {"a": {"op": "sum", "field": "site"}}},
        {"aggregates": {"a": {"op": "sum"}}},
        {"aggregates": {"a": {"op": "count", "field": "site"}}},
        {"aggregates": {"a": {"op": "min", "field": "missing"}}},
        {"aggregates": {"a": {"op": "count(*)"}}},
        {"aggregates": {"bad;alias": {"op": "count"}}},
        {"filters": [{"field": "failed_checks", "op": "gte", "value": True}]},
        {"filters": [{"field": "site", "op": "lt", "value": "South"}]},
        {"filters": [{"field": "failed_checks", "op": "eq", "value": 2**63}]},
        {"limit": 501},
        {"sql": "SELECT 1"},
    ]:
        assert client.post(f"{SITES}/query", json=body).status_code == 422, body
    for body in [{"queries": {}}, {"queries": {"one": {"run_id": 1}}}, {"queries": {f"q{i}": {} for i in range(17)}}]:
        assert client.post(f"{SITES}/batch", json=body).status_code == 422
    submit(register("fleet_observations"))
    assert run_once(installation)
    query = f"{PUBLICATIONS}/observations@1/query"
    for value, code in [("2026-02-01T00:00:00", 422), ("2026-02-01T00:00:00Z", 200)]:
        response = client.post(query, json={"filters": [{"field": "completed_at", "op": "gte", "value": value}], "fields": ["ref"]})
        assert response.status_code == code
        if code == 200:
            assert response.json()["rows"] == [{"ref": "b"}]
    times = client.post(
        query,
        json={
            "aggregates": {
                "earliest": {"op": "min", "field": "completed_at"},
                "latest": {"op": "max", "field": "completed_at"},
            }
        },
    )
    assert times.status_code == 200, times.text
    assert times.json()["rows"] == [{"earliest": "2026-01-01T00:00:00Z", "latest": "2026-02-01T00:00:00Z"}]


def test_sdk_large_publication(client, register, submit, installation):
    '''Server aggregation and temporary extracts process the full selection despite the JSON preview limit.'''
    raw = installation.catalog.load_table("raw.vehicles")
    raw.append(pa.table({"vehicle_ref": [f"vehicle_{i}" for i in range(800)], "fleet_number": [f"fleet_{i % 4}" for i in range(800)]}))
    published = submit(register("vehicles"))["id"]
    assert run_once(installation)
    with Ontology("http://testserver", client=client) as ontology:
        [dataset] = ontology.datasets()
        assert dataset.pipeline == "subjects@1"
        assert dataset.interface == "Inspectable@1"
        assert dataset.run_id == published
        view = ontology.publication(dataset.pipeline, run_id=published)
        sample = view.query(limit=500)
        assert len(sample.rows) == 500
        with pytest.raises(ValueError, match="Incomplete"):
            sample.complete()
        results = view.batch(
            {
                "count_all": {"aggregates": {"vehicles": {"op": "count"}}},
                "by_label": {"group_by": ["label"], "aggregates": {"vehicles": {"op": "count"}}},
                "filtered": {"equals": {"label": "fleet_0"}, "aggregates": {"vehicles": {"op": "count"}}},
            }
        )
        assert results["count_all"].complete() == [{"vehicles": 801}]
        assert sum(row["vehicles"] for row in results["by_label"].complete()) == 801
        assert results["filtered"].complete() == [{"vehicles": 200}]
        assert view.query(fields=["ref"], equals={"label": "West 42"}).complete() == [{"ref": "42"}]
        extract = view.extract(fields=["label", "ref"])
        assert extract.table.num_rows == 801
        assert extract.run_id == dataset.run_id
        assert extract.snapshot_id == dataset.snapshot_id
        with pytest.raises(httpx.HTTPStatusError) as exc:
            view.extract(limit=500)
        assert exc.value.response.status_code == 413
        assert ontology.get_object("Vehicle", "42").label == "West 42"
        submit(register("fleet_observations"))
        assert run_once(installation)
        assert ontology.related_object("Inspection", "a", "subject").label == "West 42"
        assert len(ontology.datasets()) == 2
    assert client.get("/health").is_success


def test_sdk_pins_original_publication(client, register, submit, installation):
    '''An Explorer selection can reproduce a dashboard after the next refresh has become current.'''
    binding = register()
    original = submit(binding)["id"]
    assert run_once(installation)
    sdk = Ontology("http://testserver", client=client)
    current = sdk.publication("failures_by_site@1")
    first = current.query(aggregates=WORK)
    assert first.run_id == original
    orders = installation.catalog.load_table("raw.work_orders")
    orders.overwrite(orders.scan().to_arrow().set_column(2, "is_open", pa.array([False] * 3)))
    later = submit(binding)["id"]
    assert run_once(installation)
    assert current.query(aggregates=WORK).run_id == later
    historic = sdk.publication("failures_by_site@1", run_id=first.run_id)
    assert historic.query(aggregates=WORK).complete() == [{"open_checks": 1}]
    assert current.query(aggregates=WORK).complete() == [{"open_checks": 0}]
    assert historic.extract(equals={"site": "North"}).table.column("checks_with_open_work").to_pylist() == [1]
    with pytest.raises(httpx.HTTPStatusError) as err:
        sdk.publication("failures_by_site@1", run_id=999999).query()
    assert err.value.response.status_code == 404
