"""Verify impact and readiness against factory publications with real sync checkpoints."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from refresh_factory import (
    BINDINGS,
    DECISIONS,
    GAUGE,
    INSPECTION,
    LINK,
    LOT,
    PLAN,
    POLICIES,
    PREVIEW,
    PUBLISHED,
    REPORT,
    RESULTS,
    RUNS,
    SYNCS,
    finish,
    policies,
    select_policy,
    selection,
    upload,
)

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from src.lib.db.installation import check_worker_schema, prepare_ledger
from src.lib.db.session import get_engine
from src.services.ontology.publication.service import PublicationService
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)


def preview(client, **request):
    response = client.post(PREVIEW, json=request)
    assert response.status_code == 200, response.text
    return {item["pipeline"]: item for item in response.json()}


def test_factory_impact_is_read_only(client, installation, factory, monkeypatch):
    paths = (SYNCS, BINDINGS, RUNS, PUBLISHED, "/ontology/sync-runs")
    before = [client.get(path).json() for path in paths]
    expected = {
        "results": {REPORT, GAUGE, LINK},
        "inspections": {INSPECTION, REPORT, LINK},
        "lots": {LOT, INSPECTION, LINK},
        "cells": {REPORT},
        "work_orders": {REPORT},
        "production_orders": {PLAN},
        "shifts": set(),
    }
    monkeypatch.setattr(installation.catalog, "load_table", lambda *args: pytest.fail("preview must use ledger pins"))
    initial = preview(client)
    assert set(initial) == set(factory)
    assert all(item["state"] == "current" for item in initial.values())
    for resource, affected in expected.items():
        table = f"raw.factory_{resource}"
        result = preview(client, changed_tables=[table])
        assert {key for key, item in result.items() if item["state"] != "current"} == affected
        assert {key for key, item in result.items() if item["affected_by"] == [table]} == affected
    result = preview(client, changed_tables=[RESULTS, "raw.factory_lots", RESULTS])
    assert result[LINK]["affected_by"] == ["raw.factory_lots", RESULTS]
    assert result[LINK]["waiting_for"] == [GAUGE, LOT]
    assert result[LINK]["state"] == "waiting"
    assert result[REPORT]["state"] == result[GAUGE]["state"] == "ready"
    assert list(result).index(GAUGE) < list(result).index(LINK)
    assert result[INSPECTION]["parents"] == {}
    assert [client.get(path).json() for path in paths] == before
    assert not run_once(installation)


def test_await_checkpoint_then_await_matching_endpoint(client, installation, factory, submit):
    rows = datasets()["erp_results"]
    rows[0]["in_spec"] = False
    upload(client, "results", export_csv(rows))
    assert preview(client)[REPORT]["state"] == "current"
    assert run_once(installation)
    result = preview(client)
    assert result[REPORT]["changed_tables"] == result[GAUGE]["changed_tables"] == [RESULTS]
    assert result[LINK]["waiting_for"] == [GAUGE]
    gauge = submit(factory[GAUGE])
    assert preview(client)[GAUGE]["active_run_id"] == gauge["id"]
    assert client.post(f"{RUNS}/{gauge['id']}/cancel").status_code == 200
    stopped = preview(client)
    assert stopped[GAUGE]["blockers"] == [{"reason": "stopped_refresh", "dependency": str(gauge["id"])}]
    assert stopped[LINK]["blockers"] == [{"reason": "blocked_parent", "dependency": GAUGE}]
    assert stopped[REPORT]["state"] == "ready"

    gauge = finish(installation, client, submit(factory[GAUGE]))
    ready = preview(client)
    assert ready[LINK]["state"] == "ready"
    assert ready[LINK]["changed_parents"] == [GAUGE]
    assert ready[LINK]["parents"][GAUGE] == gauge["id"]
    finish(installation, client, submit(factory[LINK]))
    assert preview(client)[LINK]["state"] == "current"
    old = client.get(PUBLISHED).json()
    upload(client, "results", b"wrong,shape\n1,2\n")
    assert run_once(installation)
    failed = preview(client)
    assert failed[GAUGE]["blockers"] == [{"reason": "sync_failed", "dependency": RESULTS}]
    assert failed[PLAN]["state"] == "current"
    assert client.get(PUBLISHED).json() == old


def test_preview_requires_an_explicit_reviewed_binding(client, installation, factory):
    body = client.get(f"{BINDINGS}/{factory[REPORT]}").json()
    body["sources"].pop("orders")
    revision = client.post(BINDINGS, json={"pipeline": REPORT, "sources": body["sources"]}).json()["id"]
    assert preview(client)[REPORT]["binding_id"] == factory[REPORT]
    selection = {"binding_id": revision, "expected_published_binding_id": factory[REPORT]}
    proposed = preview(client, bindings={REPORT: selection}, changed_tables=["raw.factory_work_orders"])
    assert proposed[REPORT]["affected_by"] == []
    assert proposed[REPORT]["blockers"] == [{"reason": "unverified_binding", "dependency": REPORT}]
    run = client.post(RUNS, json={"binding_id": revision, "kind": "validation", "request_id": str(uuid4())}).json()
    finish(installation, client, run)
    assert preview(client, bindings={REPORT: selection})[REPORT]["state"] == "ready"
    assert preview(client)[REPORT]["state"] == "current"
    for change, code in [({"expected_published_binding_id": None}, 409), ({"binding_id": factory[LINK]}, 422), ({"binding_id": 9999}, 404)]:
        assert client.post(PREVIEW, json={"bindings": {REPORT: selection | change}}).status_code == code


def test_missing_parent_static_inputs_and_invalid_requests(client, installation, register, submit):
    assert preview(client) == {}
    assert client.post(PREVIEW, json={"changed_tables": ["raw.unknown"]}).status_code == 422
    assert client.post(PREVIEW, json={"customer": "other"}).status_code == 422
    pair = register("erp/lot_gauges")
    response = client.post(PREVIEW, json={"bindings": {LINK: {"binding_id": pair, "expected_published_binding_id": None}}})
    assert response.status_code == 409 and GAUGE in response.text and LOT in response.text
    finish(installation, client, submit(register("erp/quality")))
    report = preview(client)[REPORT]
    assert {issue["reason"] for issue in report["blockers"]} == {"static_source"}
    installation.pipeline_definitions[REPORT].version += 1
    assert client.post(PREVIEW, json={}).status_code == 409


def test_failed_gauge_isolated_until_new_checkpoint(client, installation, factory, submit):
    old = preview(client)
    rows = datasets()["erp_results"]
    rows[0]["instrument_type"] = "Conflicting description"
    upload(client, "results", export_csv(rows))
    assert run_once(installation)
    failed = submit(factory[GAUGE])
    assert run_once(installation)
    assert client.get(f"{RUNS}/{failed['id']}").json()["status"] == "failed"
    replay = client.post(f"{RUNS}/{old[GAUGE]['published_run_id']}/replay", json={"request_id": str(uuid4())})
    finish(installation, client, replay.json())
    result = preview(client)
    assert result[GAUGE]["published_run_id"] == old[GAUGE]["published_run_id"]
    assert result[GAUGE]["state"] == result[LINK]["state"] == "blocked"
    assert result[REPORT]["state"] == "ready"
    assert result[PLAN] == old[PLAN]
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    retry = preview(client)
    assert retry[GAUGE]["state"] == "ready"
    assert retry[LINK]["waiting_for"] == [GAUGE]
    installation.connections.clear()
    assert preview(client)[GAUGE]["blockers"] == [{"reason": "uninstalled_source", "dependency": RESULTS}]


def test_policy_upgrade_is_additive_and_opt_in(client, installation, factory, monkeypatch):
    publications = client.get(PUBLISHED).json()
    runs = client.get(RUNS).json()
    engine = get_engine()
    # Recreate the previous release's schema inside this test's isolated PostgreSQL namespace.
    with engine.begin() as db:
        db.exec_driver_sql("DROP TABLE ontology_refresh_decisions, ontology_refresh_policies")
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(engine)
    prepare_ledger(engine, installation)
    check_worker_schema(engine)
    assert policies(client) == {}
    assert client.get(DECISIONS).json()["items"] == []
    assert not run_once(installation)
    status = select_policy(client, REPORT, selection(factory[REPORT]))
    assert status["revision"] == 1 and status["next_due"] is None
    assert status["decision"] == preview(client)[REPORT]
    assert status["inputs"] == client.get(f"{PUBLISHED}/{REPORT}").json()["inputs"]
    prepare_ledger(engine, installation)
    assert policies(client) == {REPORT: status}
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    assert policies(client)[REPORT]["decision"]["state"] == "ready"
    assert not run_once(installation)
    assert client.get(RUNS).json() == runs
    assert client.get(PUBLISHED).json() == publications
    (record,) = client.get(DECISIONS).json()["items"]
    assert record["cause"] == "activated" and record["policy"] == status
    monkeypatch.setattr(installation, "name", "other")
    assert policies(client) == {}
    assert client.get(DECISIONS).json()["items"] == []
    assert client.put(f"{POLICIES}/{REPORT}", json=selection(factory[REPORT])).status_code == 404


def test_expected_revision_interval_and_audit(client, factory):
    path = f"{POLICIES}/{REPORT}"
    interval = selection(factory[REPORT], mode="interval", interval_seconds=120)
    for invalid in [
        {"interval_seconds": 59},
        {"interval_seconds": None},
        {"mode": "on_change"},
        {"max_input_age_seconds": {RESULTS: 0}},
        {"max_input_age_seconds": {"raw.factory_lots": 60}},
        {"customer": "other"},
        {"binding_id": factory[LINK]},
    ]:
        assert client.put(path, json=interval | invalid).status_code == 422
    assert client.put(path, json=interval | {"binding_id": 9999}).status_code == 404
    assert client.put(path, json=interval | {"enabled": False}).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.put(path, json=interval), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    active = policies(client)[REPORT]
    assert datetime.fromisoformat(active["next_due"]) - datetime.fromisoformat(active["activated_at"]) == timedelta(seconds=120)
    limits = interval | {"expected_revision": 1, "max_input_age_seconds": {RESULTS: 3600}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.put(path, json=limits), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    changed = policies(client)[REPORT]
    assert changed["revision"] == 2 and changed["next_due"] == active["next_due"]
    assert select_policy(client, REPORT, limits | {"expected_revision": 2}) == changed
    paused = select_policy(client, REPORT, limits | {"expected_revision": 2, "enabled": False})
    assert paused["next_due"] is None and paused["decision"]["state"] == "blocked"
    assert client.put(path, json=limits).status_code == 409
    resumed = select_policy(client, REPORT, limits | {"expected_revision": 3})
    assert resumed["next_due"] > changed["next_due"]
    assert resumed["revision"] == 4
    select_policy(client, LOT, selection(factory[LOT]))
    first = client.get(DECISIONS, params={"pipeline": REPORT, "limit": 2}).json()
    assert [item["cause"] for item in first["items"]] == ["resumed", "paused"]
    assert [item["policy"] for item in first["items"]] == [resumed, paused]
    cursor = first["next_cursor"]
    assert client.get(DECISIONS, params={"pipeline": LOT, "cursor": cursor}).status_code == 400
    second = client.get(DECISIONS, params={"pipeline": REPORT, "cursor": cursor}).json()
    assert [item["cause"] for item in second["items"]] == ["updated", "activated"]
    assert [item["policy"] for item in second["items"]] == [changed, active]
    assert not second["has_more"]


def test_managed_binding_selection_and_manual_retry(client, installation, factory, submit):
    original = factory[REPORT]
    original_run = submit(original)
    path = f"{POLICIES}/{REPORT}"
    assert client.put(path, json=selection(original)).status_code == 409
    finish(installation, client, original_run)
    select_policy(client, REPORT, selection(original))
    sources = client.get(f"{BINDINGS}/{original}").json()["sources"]
    sources.pop("orders")
    candidate = client.post(BINDINGS, json={"pipeline": REPORT, "sources": sources}).json()["id"]
    change = selection(candidate, 1)
    failure = client.put(path, json=change)
    assert failure.status_code == 409 and "unverified_binding" in failure.text
    request = {"binding_id": candidate, "request_id": str(uuid4())}
    check = client.post(RUNS, json=request | {"kind": "validation"})
    finish(installation, client, check.json())
    assert client.post(RUNS, json=request | {"request_id": str(uuid4())}).status_code == 409
    assert policies(client)[REPORT]["binding_id"] == original
    queued = submit(original)
    assert client.put(path, json=change).status_code == 409
    assert client.post(f"{RUNS}/{queued['id']}/cancel").status_code == 200
    selected = select_policy(client, REPORT, change)
    assert selected["decision"]["binding_changed"] and selected["decision"]["state"] == "ready"
    assert client.get(f"{PUBLISHED}/{REPORT}").json()["id"] == original_run["id"]
    assert not run_once(installation)
    request = {"binding_id": candidate, "request_id": str(uuid4())}
    with ThreadPoolExecutor(max_workers=2) as pool:
        same = list(pool.map(lambda _: client.post(RUNS, json=request), range(2)))
    assert all(r.status_code == 202 for r in same) and same[0].json()["id"] == same[1].json()["id"]
    assert client.post(RUNS, json=request | {"request_id": str(uuid4())}).status_code == 409
    paused = select_policy(client, REPORT, selection(candidate, 2, enabled=False))
    assert paused["decision"]["active_run_id"] == same[0].json()["id"]
    finish(installation, client, same[0].json())
    assert client.get(f"{PUBLISHED}/{REPORT}").json()["binding_id"] == candidate
    assert client.post(RUNS, json={"binding_id": original, "request_id": str(uuid4())}).status_code == 409
    finish(installation, client, submit(candidate))
    assert select_policy(client, REPORT, selection(original, 3))["revision"] == 4


def test_link_requires_enabled_and_current_endpoints(client, factory, installation, submit, monkeypatch):
    link = selection(factory[LINK])
    path = f"{POLICIES}/{LINK}"
    failure = client.put(path, json=link)
    assert failure.status_code == 409 and "missing_parent_policy" in failure.text
    select_policy(client, LOT, selection(factory[LOT]))
    select_policy(client, GAUGE, selection(factory[GAUGE]))
    select_policy(client, GAUGE, selection(factory[GAUGE], 1, enabled=False))
    assert client.put(path, json=link).status_code == 409
    select_policy(client, GAUGE, selection(factory[GAUGE], 2))
    active = select_policy(client, LINK, link)
    assert active["decision"]["state"] == "current"
    assert active["inputs"] == client.get(f"{PUBLISHED}/{LINK}").json()["inputs"]
    select_policy(client, GAUGE, selection(factory[GAUGE], 3, enabled=False))
    assert policies(client)[LINK]["decision"]["blockers"] == [{"reason": "blocked_parent", "dependency": GAUGE}]
    assert client.post(RUNS, json={"binding_id": factory[LINK], "request_id": str(uuid4())}).status_code == 409
    select_policy(client, GAUGE, selection(factory[GAUGE], 4))
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    assert policies(client)[LINK]["decision"]["waiting_for"] == [GAUGE]
    assert client.post(RUNS, json={"binding_id": factory[LINK], "request_id": str(uuid4())}).status_code == 409
    assert not run_once(installation)
    gauge = finish(installation, client, submit(factory[GAUGE]))
    assert policies(client)[LINK]["decision"]["parents"][GAUGE] == gauge["id"]
    finish(installation, client, submit(factory[LINK]))
    assert policies(client)[LINK]["decision"]["state"] == "current"

    # Finish a parent recompute immediately after reading the old publication, before the
    # link can be queued. Even unchanged raw tables must not conceal the new endpoint pin.
    recompute = submit(factory[GAUGE])
    get_current = PublicationService.get_current_runs

    def finish_parent(service, pipelines=None):
        before = get_current(service, pipelines)
        assert run_once(installation)
        return before

    with monkeypatch.context() as patch:
        patch.setattr(PublicationService, "get_current_runs", finish_parent)
        response = client.post(RUNS, json={"binding_id": factory[LINK], "request_id": str(uuid4())})
        assert response.status_code == 409
    assert policies(client)[LINK]["decision"]["parents"][GAUGE] == recompute["id"]
    assert not run_once(installation)


def test_input_age_tracks_only_successful_checkpoints(client, factory, installation, submit):
    report = selection(factory[REPORT], max_input_age_seconds={RESULTS: 3600})
    status = select_policy(client, REPORT, report)
    select_policy(client, GAUGE, selection(factory[GAUGE]))
    with get_engine().begin() as db:
        db.exec_driver_sql("""
            UPDATE ontology_sync_runs SET finished_at = now() - interval '2 hours'
            WHERE sync_id = (SELECT id FROM ontology_syncs WHERE destination = 'raw.factory_results')
        """)
    upload(client, "results", b"wrong,shape\n1,2\n")
    expired = {"reason": "expired_input", "dependency": RESULTS}
    assert policies(client)[REPORT]["decision"]["blockers"] == [expired]
    assert policies(client)[GAUGE]["decision"]["state"] == "current"
    assert run_once(installation)
    failed = policies(client)[REPORT]
    assert failed["inputs"] == status["inputs"]
    assert failed["decision"]["blockers"] == [expired, {"reason": "sync_failed", "dependency": RESULTS}]
    assert client.post(RUNS, json={"binding_id": factory[REPORT], "request_id": str(uuid4())}).status_code == 409
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    assert policies(client)[REPORT]["decision"]["state"] == "ready"
    failed_run = submit(factory[REPORT])
    assert client.post(f"{RUNS}/{failed_run['id']}/cancel").status_code == 200
    assert policies(client)[REPORT]["decision"]["blockers"][0]["reason"] == "stopped_refresh"
    finish(installation, client, submit(factory[REPORT]))
    assert policies(client)[REPORT]["decision"]["state"] == "current"
    installation.connections.clear()
    assert all(b["reason"] == "uninstalled_source" for b in policies(client)[REPORT]["decision"]["blockers"])
    paused = select_policy(client, REPORT, report | {"enabled": False, "expected_revision": 1})
    assert not paused["enabled"]
    assert client.put(f"{POLICIES}/{REPORT}", json=report | {"expected_revision": 2}).status_code == 409


def test_static_sources_remain_manual(client, installation, register, submit):
    binding_id = register("erp/quality")
    finish(installation, client, submit(binding_id))
    problem = client.put(f"{POLICIES}/{REPORT}", json=selection(binding_id))
    assert problem.status_code == 409 and "static_source" in problem.text
    assert policies(client) == {}
    assert client.get(DECISIONS).json()["items"] == []
    finish(installation, client, submit(binding_id))
