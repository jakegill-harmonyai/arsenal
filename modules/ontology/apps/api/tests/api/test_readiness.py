"""Exercise operational readiness from committed deliveries through application inputs."""

from uuid import uuid4

import pytest
from refresh_factory import GAUGE, LINK, LOT, PLAN, REPORT, RESULTS, RUNS, finish, select_policy, selection, upload

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from src.lib.db.session import get_engine
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)
URL = "/ontology/management/readiness"


def report(client):
    response = client.get(URL)
    assert response.status_code == 200, response.text
    return response.json()


def quality_contract(age=None):
    data = {"kind": "dataset", "key": ["site"], "fields": {"site": {"type": "string"}}}
    if age is not None:
        data["max_source_age_seconds"] = age
    site = {"name": "quality", "version": 1, "title": "Quality", "inputs": [{"name": "sites", **data}]}
    lot = {"name": "subject", "kind": "object", "interface": "Inspectable@1", "fields": {f: {"type": "string"} for f in ["ref", "label"]}}
    selection = {"name": "selection", "version": 1, "title": "Lot selection", "inputs": [lot]}
    specs = [
        site,
        selection,
        {**site, "name": "unassigned"},
        {**selection, "name": "extra", "inputs": [lot, {**data, "name": "sites", "required": False}]},
    ]
    totals = {"capability": "quality", "version": 1, "input": "sites", "resource": REPORT, "fields": {"site": "site"}}
    subject = {"capability": "selection", "version": 1, "input": "subject", "resource": "ProductionLot", "fields": {"ref": "ref", "label": "label"}}
    return {
        "revision": 0,
        "resources": [{"kind": "dataset", "name": REPORT, "provided": True}, {"kind": "object", "name": "ProductionLot", "provided": True}],
        "requirements": {"capabilities": specs},
        "bindings": [totals, subject, {**subject, "capability": "extra"}],
    }


def capabilities(data):
    (app,) = data["applications"]
    return {item["capability"]: item for item in app["capabilities"]}


def expire_results():
    with get_engine().begin() as db:
        db.exec_driver_sql("""
            UPDATE ontology_sync_runs SET finished_at = now() - interval '2 hours'
            WHERE sync_id = (SELECT id FROM ontology_syncs WHERE destination = 'raw.factory_results')
            AND status='succeeded'
        """)


def test_delivery_failure_then_recovery_needs_a_new_publication(client, factory, installation, submit):
    app = uuid4()
    assert client.put(f"/ontology/contracts/{app}", json=quality_contract(3600)).is_success
    select_policy(client, REPORT, selection(factory[REPORT], max_input_age_seconds={RESULTS: 7200}))
    baseline = report(client)
    pipeline = baseline["pipelines"][REPORT]
    assert pipeline["state"] == "ready"
    assert pipeline["sources"][RESULTS]["freshness"] == "current"
    assert pipeline["sources"][RESULTS]["sync"] == "results"
    assert "raw.factory_cells" in pipeline["sources"]
    caps = capabilities(baseline)
    assert caps["quality"]["usable"] and caps["selection"]["usable"]
    assert caps["extra"]["state"] == "degraded" and caps["extra"]["usable"]
    assert caps["extra"]["inputs"][1]["status"] == "optional"
    assert caps["unassigned"]["state"] == "unavailable"
    assert not caps["unassigned"]["usable"]
    publication = pipeline["publication"]

    upload(client, "results", b"wrong,shape\n1,2\n")
    assert run_once(installation)
    failed = report(client)
    report_status = failed["pipelines"][REPORT]
    assert report_status["sources"][RESULTS]["blocker"] == "sync_failed"
    assert report_status["policy_decision"]["state"] == "blocked"
    assert report_status["publication"] == publication
    assert capabilities(failed)["quality"]["state"] == "degraded"
    assert capabilities(failed)["quality"]["usable"]
    assert capabilities(failed)["selection"]["state"] == "ready"
    assert failed["pipelines"][PLAN]["state"] == "ready"
    url = f"/applications/{app}/ontology/publications/quality.sites@1/query"
    assert client.post(url, json={"run_id": publication["run_id"]}).is_success

    expire_results()
    upload(client, "results", export_csv(datasets()["erp_results"]))
    stale = report(client)
    assert stale["pipelines"][REPORT]["sources"][RESULTS]["blocker"] == "sync_failed"
    assert not capabilities(stale)["quality"]["usable"]
    assert capabilities(stale)["quality"]["inputs"][0]["expired_sources"] == [RESULTS]
    assert run_once(installation)
    pending = report(client)
    current = pending["pipelines"][REPORT]
    assert current["policy_decision"]["state"] == "ready"
    source = current["sources"][RESULTS]
    assert source["advanced"] and source["blocker"] is None
    assert source["snapshot"] != source["checkpoint"] and source["age_seconds"] >= 7200
    assert source["freshness"] == "expired" and current["state"] == "stale"
    assert capabilities(pending)["quality"]["state"] == "stale"
    assert current["publication"] == publication
    queued = submit(factory[REPORT])
    running = report(client)["pipelines"][REPORT]
    assert running["latest_refresh"]["status"] == "queued"
    assert running["publication"] == publication
    finish(installation, client, queued)
    restored = report(client)
    assert restored["pipelines"][REPORT]["publication"]["run_id"] == queued["id"]
    assert capabilities(restored)["quality"]["state"] == "ready"
    assert not restored["pipelines"][REPORT]["sources"][RESULTS]["advanced"]


def test_failed_refresh_and_link_dependency_are_isolated_from_replay(client, factory, installation, submit):
    select_policy(client, GAUGE, selection(factory[GAUGE], max_input_age_seconds={RESULTS: 3600}))
    baseline = report(client)
    gauge = baseline["pipelines"][GAUGE]["publication"]
    rows = datasets()["erp_results"]
    rows[0]["instrument_type"] = "Conflicting description"
    upload(client, "results", export_csv(rows))
    assert run_once(installation)
    failed = submit(factory[GAUGE])
    assert run_once(installation)
    replay = client.post(f"{RUNS}/{gauge['run_id']}/replay", json={"request_id": str(uuid4())})
    finish(installation, client, replay.json())
    status = report(client)
    pipeline = status["pipelines"][GAUGE]
    assert pipeline["latest_refresh"]["run_id"] == failed["id"]
    assert pipeline["latest_refresh"]["status"] == "failed"
    assert pipeline["publication"] == gauge and pipeline["usable"]
    assert pipeline["policy_decision"]["blockers"][0]["reason"] == "stopped_refresh"
    assert status["pipelines"][LINK]["state"] == "degraded"
    expire_results()
    stale = report(client)
    resources = {r["name"]: r for r in stale["resources"]}
    assert resources["Gauge"]["state"] == resources["InspectedWith"]["state"] == "stale"
    assert resources["ProductionLot"]["state"] == "ready"
    assert set(resources["InspectedWith"]["pipelines"]) == {GAUGE, LOT, LINK}
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    finish(installation, client, submit(factory[GAUGE]))
    changed = report(client)["pipelines"]
    assert changed[LINK]["changed_parents"] == [GAUGE]
    assert changed[LINK]["state"] == "stale"
    finish(installation, client, submit(factory[LINK]))
    assert report(client)["pipelines"][LINK]["state"] == "ready"


def test_readiness_without_publications_or_managed_delivery_times(client, register, submit, installation):
    assert client.get(URL, params={"customer": "other"}).status_code == 422
    initial = report(client)
    assert initial["applications"] == []
    assert all(p["state"] == "unavailable" and not p["publication"] for p in initial["pipelines"].values())
    finish(installation, client, submit(register("erp/lots")))
    finish(installation, client, submit(register("erp/quality")))
    url = f"/ontology/contracts/{uuid4()}"
    assert client.put(url, json=quality_contract(0)).status_code == 422
    assert client.put(url, json=quality_contract(60)).is_success
    assert client.put(url, json={**quality_contract(30), "revision": 1}).status_code == 422
    data = report(client)
    quality = capabilities(data)["quality"]
    assert quality["state"] == "unavailable"
    assert quality["inputs"][0]["status"] == "bound"
    assert "raw.erp_results" in quality["inputs"][0]["unknown_sources"]
    assert data["pipelines"][REPORT]["sources"]["raw.erp_results"]["age_seconds"] is None
    assert capabilities(data)["selection"]["state"] == "ready"


def test_contract_budgets_are_independent_for_the_same_publication(client, factory, installation):
    strict, tolerant, legacy = [str(uuid4()) for _ in range(3)]
    for app, age in [(strict, 3600), (tolerant, 14400)]:
        assert client.put(f"/ontology/contracts/{app}", json=quality_contract(age)).is_success
    legacy_body = {"resources": quality_contract()["resources"], "revision": 0}
    assert client.put(f"/ontology/contracts/{legacy}", json=legacy_body).is_success
    expire_results()
    result = report(client)
    assert result["pipelines"][REPORT]["state"] == "ready"
    apps = {item["application_id"]: item for item in result["applications"]}
    assert apps[strict]["capabilities"][0]["state"] == "stale"
    assert apps[tolerant]["capabilities"][0]["state"] == "ready"
    assert apps[legacy]["capabilities"] == []
    assert len(apps[legacy]["resources"]) == 2
    assert all(item["usable"] for item in apps[legacy]["resources"])
    installation.connections.clear()
    missing = report(client)["pipelines"][REPORT]
    assert missing["sources"][RESULTS]["blocker"] == "uninstalled_source"
    assert missing["state"] == "degraded" and missing["usable"]


def test_optional_pipeline_input_is_distinct_from_a_failed_delivery(client, register, installation, submit):
    binding = client.get(f"/ontology/bindings/{register('erp/quality')}").json()
    binding["sources"].pop("orders")
    created = client.post("/ontology/bindings", json={"pipeline": REPORT, "sources": binding["sources"]})
    finish(installation, client, submit(created.json()["id"]))
    pipeline = report(client)["pipelines"][REPORT]
    assert pipeline["missing_optional_inputs"] == ["orders"]
    assert pipeline["usable"] and pipeline["state"] == "degraded"
    assert all(item["blocker"] is None for item in pipeline["sources"].values())


def test_link_capability_inherits_endpoint_budget_even_when_endpoint_is_optional(client, factory):
    obj = {"kind": "object", "fields": {"ref": {"type": "string"}, "label": {"type": "string"}}}
    inputs = [
        {"name": "tools", "kind": "link", "source": "lot", "target": "tool", "cardinality": "many_to_many"},
        {**obj, "name": "lot", "interface": "Inspectable@1"},
        {**obj, "name": "tool", "interface": "Gauge@1", "required": False, "max_source_age_seconds": 3600},
    ]
    capability = {"name": "trace", "version": 1, "title": "Traceability", "inputs": inputs}
    objects = {"lot": "ProductionLot", "tool": "Gauge", "tools": "InspectedWith"}
    selections = [{"kind": item["kind"], "name": objects[item["name"]], "provided": True} for item in inputs]
    bindings = [
        {"capability": "trace", "version": 1, "input": name, "resource": objects[name], "fields": fields}
        for name, fields in [
            ("lot", {"ref": "ref", "label": "label"}),
            ("tool", {"ref": "ref", "label": "instrument"}),
            ("tools", {}),
        ]
    ]
    body = {"revision": 0, "resources": selections, "bindings": bindings, "requirements": {"capabilities": [capability]}}
    saved = client.put(f"/ontology/contracts/{uuid4()}", json=body)
    assert saved.is_success, saved.text
    assert capabilities(report(client))["trace"]["state"] == "ready"
    expire_results()
    trace = capabilities(report(client))["trace"]
    assert trace["state"] == "stale" and not trace["usable"]
    assert [item["state"] for item in trace["inputs"]] == ["stale", "ready", "stale"]
    assert trace["inputs"][2]["expired_sources"] == [RESULTS]
