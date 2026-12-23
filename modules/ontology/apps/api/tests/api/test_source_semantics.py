"""Source definitions and coverage pinned to published inputs, independent of compute."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from refresh_factory import LOT, REPORT, RESULTS, RUNS, finish, select_policy, selection, upload
from test_readiness import capabilities, quality_contract, report

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from src.services.ontology.refresh.worker import reconcile_once
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)
ROOT = "/ontology/management/sources"
INSPECTIONS = "raw.factory_inspections"


def source(client, table):
    response = client.get(f"/ontology/sources/{table}")
    assert response.is_success, response.text
    return response.json()["snapshot"]


def define(client, table, key, version=0, **config):
    body = {
        "table_uuid": source(client, table)["uuid"],
        "expected_version": version,
        "owner": "Quality",
        "natural_key": [key],
        "update_mode": "snapshot",
        "correction_policy": "replace",
        **config,
    }
    return client.put(f"{ROOT}/{table}", json=body)


def coverage(client, table, hours=2, version=1):
    pin = source(client, table)
    return {
        "table_uuid": pin["uuid"],
        "snapshot_id": pin["snapshot_id"],
        "version": version,
        "complete_through": (datetime.now(UTC) - timedelta(hours=hours)).isoformat(),
    }


def test_source_revision_validates_the_registered_schema(client):
    table = "raw.erp_inspections"
    assert client.get(ROOT).json() == []
    for change in [
        {"event_time": "inspection_no"},
        {"natural_key": ["missing"]},
        {"natural_key": ["inspection_no", "inspection_no"]},
        {"valid_from": "inspected_at"},
        {"timezone": "Invalid/Zone"},
        {"max_coverage_age_seconds": 0},
        {"update_mode": "append"},
    ]:
        assert define(client, table, "inspection_no", **change).status_code == 422
    assert define(client, table, "inspection_no", table_uuid=str(uuid4())).status_code == 409
    first = define(client, table, "inspection_no", event_time="inspected_at", modified_at="recorded_at", timezone="America/Detroit")
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 1
    assert define(client, table, "inspection_no").status_code == 409
    assert define(client, table, "inspection_no", version=1, owner="ERP").json()["version"] == 2
    assert client.get(ROOT).json()[0]["owner"] == "ERP"
    assert client.get(f"{ROOT}/{table}?version=1").json() == first.json()
    assert client.get(f"{ROOT}/{table}?version=3").status_code == 404
    assert define(
        client, "raw.erp_cells", "cell_no", natural_key=["division", "cell_no", "valid_from"], valid_from="valid_from", valid_to="valid_to"
    ).is_success


def test_coverage_requires_an_exact_pin_and_never_rewrites_a_run(client, installation, submit, register):
    table = "raw.erp_inspections"
    url = f"{ROOT}/{table}/coverage"
    binding = register("erp/quality")
    assert define(client, table, "inspection_no", event_time="inspected_at", max_coverage_age_seconds=3600).is_success
    queued = submit(binding)
    body = coverage(client, table)
    for change, status in [
        ({"version": 2}, 409),
        ({"table_uuid": str(uuid4())}, 409),
        ({"snapshot_id": "123"}, 409),
        ({"complete_through": "2025-01-01T10:15:00"}, 422),
        ({"complete_through": "2099-01-01T00:00:00Z"}, 422),
    ]:
        assert client.put(url, json=body | change).status_code == status
    saved = client.put(url, json=body)
    assert saved.is_success, saved.text
    assert client.put(url, json=body).json() == saved.json()
    assert client.put(url, json=coverage(client, table, 1)).status_code == 409
    first = finish(installation, client, queued)
    assert first["source_semantics"][table]["complete_through"] is None
    assert report(client)["pipelines"][REPORT]["state"] == "unavailable"
    second = finish(installation, client, submit(binding))
    assert report(client)["pipelines"][REPORT]["state"] == "stale"
    assert define(client, table, "inspection_no", version=1, owner="Another team").is_success
    assert report(client)["pipelines"][REPORT]["sources"][table]["definition"]["version"] == 1
    replay = client.post(f"{RUNS}/{second['id']}/replay", json={"request_id": str(uuid4())})
    assert finish(installation, client, replay.json())["source_semantics"] == second["source_semantics"]
    third = finish(installation, client, submit(binding))
    assert third["source_semantics"][table]["definition"]["version"] == 2
    assert third["source_semantics"][table]["complete_through"] is None


def test_delivery_and_business_freshness_are_independent(client, factory, submit, installation):
    app = f"/ontology/contracts/{uuid4()}"
    spec = quality_contract(3600)
    requirement = spec["requirements"]["capabilities"][1]["inputs"][0]
    requirement["max_coverage_age_seconds"] = 3600
    assert client.put(app, json=spec).is_success
    assert define(client, RESULTS, "reading_no", max_delivery_age_seconds=7200, max_coverage_age_seconds=3600).is_success
    assert client.put(f"{ROOT}/{RESULTS}/coverage", json=coverage(client, RESULTS)).is_success
    assert define(client, "raw.factory_lots", "lot_no").is_success
    # A definition and declaration apply to future runs only.
    baseline = report(client)
    assert baseline["pipelines"][REPORT]["state"] == "ready"
    assert capabilities(baseline)["selection"]["inputs"][0]["unknown_coverage"] == ["raw.factory_lots"]
    finish(installation, client, submit(factory[REPORT]))
    state = report(client)
    delivery = state["pipelines"][REPORT]["sources"][RESULTS]
    assert delivery["freshness"] == "current"
    assert delivery["coverage_freshness"] == "expired"
    assert delivery["coverage_age_seconds"] >= 7200
    assert capabilities(state)["quality"]["state"] == "stale"
    assert capabilities(state)["quality"]["inputs"][0]["expired_coverage"] == [RESULTS]
    assert capabilities(state)["selection"]["state"] == "unavailable"
    assert client.put(f"{ROOT}/raw.factory_lots/coverage", json=coverage(client, "raw.factory_lots")).is_success
    finish(installation, client, submit(factory[LOT]))
    state = report(client)
    assert state["pipelines"][LOT]["state"] == "ready"
    assert capabilities(state)["selection"]["inputs"][0]["expired_coverage"] == ["raw.factory_lots"]
    assert capabilities(state)["selection"]["state"] == "stale"

    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    finish(installation, client, submit(factory[REPORT]))
    missing = report(client)
    assert missing["pipelines"][REPORT]["state"] == "unavailable"
    assert capabilities(missing)["quality"]["inputs"][0]["unknown_coverage"] == [RESULTS]
    assert client.put(f"{ROOT}/{RESULTS}/coverage", json=coverage(client, RESULTS, 0.25)).is_success
    finish(installation, client, submit(factory[REPORT]))
    current = report(client)
    assert capabilities(current)["quality"]["state"] == "ready"
    assert capabilities(current)["selection"]["state"] == "stale"


def test_upload_commits_coverage_with_checkpoint_and_retries_preserve_intent(client, factory, installation):
    select_policy(client, REPORT, selection(factory[REPORT]))
    assert define(client, RESULTS, "reading_no", max_coverage_age_seconds=3600).is_success
    url = f"{ROOT}/{RESULTS}/coverage"
    data = export_csv(datasets()["erp_results"])
    original = source(client, RESULTS)
    params = {
        "request_id": str(uuid4()),
        "source_version": 1,
        "complete_through": (datetime.now(UTC) - timedelta(minutes=10)).isoformat(),
    }

    def send(options, payload=data):
        return client.post("/ontology/syncs/results/uploads", params=options, content=payload, headers={"content-type": "application/octet-stream"})

    assert send({"request_id": str(uuid4()), "source_version": 1}).status_code == 422
    assert send(params | {"source_version": 2}).status_code == 409
    assert send(params | {"complete_through": "2099-01-01T00:00:00Z"}).status_code == 422
    assert send(params | {"request_id": str(uuid4())}, b"bad\ncsv\n").status_code == 202
    assert run_once(installation)
    assert client.get(url).status_code == 404
    queued = send(params)
    assert queued.status_code == 202, queued.text
    assert send(params).json()["id"] == queued.json()["id"]
    assert send(params | {"complete_through": "2020-01-01T00:00:00Z"}).status_code == 409
    assert send({"request_id": params["request_id"]}).status_code == 409
    assert client.get(url).status_code == 404
    assert run_once(installation)
    checkpoint = source(client, RESULTS)
    assert checkpoint != original
    receipt = client.get(url).json()
    assert receipt["snapshot_id"] == checkpoint["snapshot_id"]
    assert datetime.fromisoformat(receipt["complete_through"]) == datetime.fromisoformat(params["complete_through"])
    assert send(params).json()["status"] == "succeeded"
    (scheduled,) = reconcile_once(installation)
    result = finish(installation, client, {"id": scheduled})
    assert result["source_semantics"][RESULTS]["complete_through"] == receipt["complete_through"]
    assert report(client)["pipelines"][REPORT]["sources"][RESULTS]["coverage_freshness"] == "current"
