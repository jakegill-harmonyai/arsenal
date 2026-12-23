"""On-change scheduling using isolated PostgreSQL and real factory Iceberg snapshots."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

import pytest
from refresh_factory import (
    BINDINGS,
    DECISIONS,
    GAUGE,
    LINK,
    LOT,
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
from sqlalchemy import text

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from src import worker as process
from src.lib.db.installation import check_worker_schema, prepare_ledger
from src.lib.db.session import get_engine
from src.services.ontology.refresh import worker
from src.services.ontology.refresh.worker import RECHECK, reconcile_once
from src.worker import run_once, sync_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)


def enable(client, factory, *pipelines):
    for pipeline in pipelines or factory:
        select_policy(client, pipeline, selection(factory[pipeline]))


def publications(client):
    return {item["pipeline"]: item["run_id"] for item in client.get(PUBLISHED).json()}


def deliver(client, installation, *, conflict=False):
    results = datasets()["erp_results"]
    reading = results[0]
    assert reading["reading_no"] == "R-00001"
    reading["in_spec"] = False
    reading["deviation_um"] = reading["limit_um"] + 1
    if conflict:
        reading["instrument_type"] = "Conflicting description"
    upload(client, "results", export_csv(results))
    assert sync_once(installation)
    return next(item["checkpoint"] for item in client.get(SYNCS).json() if item["name"] == "results")


def history(client):
    response = client.get(DECISIONS)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_csv_correction_refreshes_exactly_three_outputs(client, installation, factory, monkeypatch):
    enable(client, factory)
    old = publications(client)
    checkpoint = deliver(client, installation)
    assert not run_once(installation)  # worker opt-in is independent of policy configuration
    monkeypatch.setenv("ONTOLOGY_REFRESH_ON_CHANGE", "1")
    assert run_once(installation)
    monkeypatch.delenv("ONTOLOGY_REFRESH_ON_CHANGE")
    assert run_once(installation)
    intermediate = publications(client)
    assert {key for key in old if intermediate[key] != old[key]} == {GAUGE, REPORT}
    assert not run_once(installation)
    now = datetime.now(UTC) + RECHECK
    (link,) = reconcile_once(installation, now=now)
    assert run_once(installation)
    current = publications(client)
    assert current == intermediate | {LINK: link}
    assert reconcile_once(installation, now=now + RECHECK) == []
    records = history(client)
    assert reconcile_once(installation, now=now + RECHECK * 2) == []
    assert history(client) == records
    queued = [item for item in records if item["cause"] == "on_change"]
    assert len(queued) == 3 and len(client.get(RUNS).json()["items"]) == len(old) + 3
    assert any(item["policy"]["decision"]["waiting_for"] == [GAUGE] for item in records)
    for entry in queued:
        policy = entry["policy"]
        run = client.get(f"{RUNS}/{entry['run_id']}").json()
        assert run["status"] == "succeeded" and run["kind"] == "refresh"
        assert run["inputs"] == policy["inputs"]
        assert run["inputs"][RESULTS] == checkpoint
        assert current[policy["pipeline"]] == run["id"]
    assert queued[0]["policy"]["decision"]["parents"] == {GAUGE: current[GAUGE], LOT: old[LOT]}

    def report(run_id):
        response = client.post(f"{PUBLISHED}/{REPORT}/query", json={"run_id": run_id})
        return {row["site"]: row for row in response.json()["rows"]}

    before, after = report(old[REPORT]), report(current[REPORT])
    assert before["Cleveland"]["failed_inspections"] == 42
    assert before["Cleveland"]["failed_checks"] == 46
    assert after.pop("Cleveland") == {"site": "Cleveland", "failed_inspections": 43, "failed_checks": 47, "checks_with_open_work": 38}
    before.pop("Cleveland")
    assert before == after
    count = {"aggregates": {"pairs": {"op": "count"}}}
    for run_id in (old[LINK], current[LINK]):
        assert client.post(f"{PUBLISHED}/{LINK}/query", json=count | {"run_id": run_id}).json()["rows"] == [{"pairs": 720}]


def test_concurrent_planners_coalesce_changes_and_recover_after_rollback(client, installation, factory, monkeypatch):
    enable(client, factory, REPORT)
    first = deliver(client, installation)
    now = datetime.now(UTC)
    original = worker.enqueue
    before = history(client)

    def interrupted(*args, **kwargs):
        assert original(*args, **kwargs)
        raise RuntimeError("interrupt after insert")

    with monkeypatch.context() as patch:
        patch.setattr(worker, "enqueue", interrupted)
        with pytest.raises(RuntimeError, match="interrupt"):
            reconcile_once(installation, now=now)
    assert history(client) == before and not run_once(installation)

    def race(instant):
        with ThreadPoolExecutor(max_workers=2) as pool:
            batches = list(pool.map(lambda _: reconcile_once(installation, now=instant), range(2)))
        return [run for batch in batches for run in batch]

    (run,) = race(now)
    deliver(client, installation)
    latest = deliver(client, installation)
    assert first != latest
    assert race(now + RECHECK) == []
    assert client.get(f"{RUNS}/{run}").json()["inputs"][RESULTS] == first
    assert run_once(installation)
    (followup,) = race(now + RECHECK * 2)
    assert client.get(f"{RUNS}/{followup}").json()["inputs"][RESULTS] == latest
    assert run_once(installation)
    assert race(now + RECHECK * 3) == []
    assert [item["run_id"] for item in history(client) if item["run_id"]] == [followup, run]


def test_failed_parent_stops_until_correction_and_replay_is_inert(client, installation, factory):
    enable(client, factory, REPORT, GAUGE, LOT, LINK)
    old = publications(client)
    deliver(client, installation, conflict=True)
    now = datetime.now(UTC)
    assert len(reconcile_once(installation, now=now)) == 2
    assert run_once(installation) and run_once(installation)
    assert publications(client)[REPORT] != old[REPORT]
    assert publications(client)[GAUGE] == old[GAUGE] and publications(client)[LINK] == old[LINK]
    assert reconcile_once(installation, now=now + RECHECK) == []
    blocked = policies(client)
    assert blocked[GAUGE]["decision"]["blockers"][0]["reason"] == "stopped_refresh"
    assert blocked[LINK]["decision"]["blockers"] == [{"reason": "blocked_parent", "dependency": GAUGE}]
    replay = client.post(f"{RUNS}/{old[GAUGE]}/replay", json={"request_id": str(uuid4())})
    finish(installation, client, replay.json())
    assert reconcile_once(installation, now=now + RECHECK * 2) == []
    assert publications(client)[GAUGE] == old[GAUGE]
    deliver(client, installation)
    assert len(reconcile_once(installation, now=now + RECHECK * 3)) == 2
    assert run_once(installation) and run_once(installation)
    (link,) = reconcile_once(installation, now=now + RECHECK * 4)
    assert run_once(installation) and publications(client)[LINK] == link


def test_stale_planner_retries_after_manual_submission(client, installation, factory, submit, monkeypatch):
    enable(client, factory, REPORT)
    deliver(client, installation)
    now = datetime.now(UTC) + RECHECK
    claim = worker._claim
    attempts = []
    manual = []

    def submit_after_snapshot(session, catalog, instant, modes):
        attempts.append(session.scalar(text("SELECT pg_current_snapshot()::text")))
        if not manual:
            manual.append(submit(factory[REPORT]))
        return claim(session, catalog, instant, modes)

    with monkeypatch.context() as patch:
        patch.setattr(worker, "_claim", submit_after_snapshot)
        assert reconcile_once(installation, now=now) == []
    assert len(attempts) == 2
    assert len(client.get(RUNS).json()["items"]) == len(factory) + 1
    assert client.post(f"{RUNS}/{manual[0]['id']}/cancel").status_code == 200
    assert reconcile_once(installation, now=now + RECHECK) == []
    assert history(client)[0]["policy"]["decision"]["blockers"][0]["reason"] == "stopped_refresh"
    deliver(client, installation)
    (automatic,) = reconcile_once(installation, now=now + 2 * RECHECK)
    conflict = client.post(RUNS, json={"binding_id": factory[REPORT], "request_id": str(uuid4())})
    assert conflict.status_code == 409
    finish(installation, client, {"id": automatic})


def test_upgrade_preserves_policies_and_respects_pauses_and_interval_parents(client, installation, factory, submit):
    enable(client, factory, REPORT, LOT)
    select_policy(client, REPORT, selection(factory[REPORT], 1, enabled=False))
    interval = select_policy(client, GAUGE, selection(factory[GAUGE], mode="interval", interval_seconds=60))
    select_policy(client, LINK, selection(factory[LINK]))
    before = history(client)
    engine = get_engine()
    # Simulate the policy-only release in this test's isolated schema.
    with engine.begin() as db:
        db.exec_driver_sql("ALTER TABLE ontology_refresh_policies DROP COLUMN next_check")
        db.exec_driver_sql("ALTER TABLE ontology_refresh_decisions DROP COLUMN run_id")
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(engine)
    for _ in range(2):
        prepare_ledger(engine, installation)
        check_worker_schema(engine)
    assert history(client) == before
    deliver(client, installation)
    later = datetime.fromisoformat(interval["next_due"]) + RECHECK
    assert reconcile_once(installation, modes=frozenset({"on_change"}), now=later) == []
    assert history(client)[0]["policy"]["decision"]["waiting_for"] == [GAUGE]
    assert policies(client)[GAUGE]["next_due"] == interval["next_due"]
    finish(installation, client, submit(factory[GAUGE]))
    (link,) = reconcile_once(installation, modes=frozenset({"on_change"}), now=later + RECHECK)
    assert client.get(f"{RUNS}/{link}").json()["pipeline"] == LINK
    finish(installation, client, {"id": link})
    select_policy(client, REPORT, selection(factory[REPORT], 2))
    (report,) = reconcile_once(installation, modes=frozenset({"on_change"}), now=later + 2 * RECHECK)
    assert client.get(f"{RUNS}/{report}").json()["pipeline"] == REPORT


def test_locked_producer_and_pending_replacement_do_not_unblock_link(client, installation, factory):
    enable(client, factory, GAUGE, LOT, LINK)
    deliver(client, installation)
    now = datetime.now(UTC)
    # A different worker owns the producer. The child still has to evaluate its dependencies.
    with get_engine().begin() as other:
        other.execute(text("SELECT * FROM ontology_refresh_policies WHERE pipeline = :name FOR UPDATE"), {"name": GAUGE})
        assert reconcile_once(installation, now=now) == []
        assert history(client)[0]["policy"]["decision"]["waiting_for"] == [GAUGE]
    upload(client, "results", b"wrong,shape\n1,2\n")
    assert sync_once(installation)
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert reconcile_once(installation, now=now + RECHECK) == []
    assert policies(client)[GAUGE]["decision"]["blockers"] == [{"reason": "sync_failed", "dependency": RESULTS}]
    assert sync_once(installation)
    (gauge,) = reconcile_once(installation, now=now + RECHECK * 2)
    assert client.get(f"{RUNS}/{gauge}").json()["pipeline"] == GAUGE


def test_only_explicit_binding_replacement_changes_ownership(client, installation, factory):
    enable(client, factory, REPORT)
    sources = client.get(f"{BINDINGS}/{factory[REPORT]}").json()["sources"]
    sources.pop("orders")
    candidate = client.post(BINDINGS, json={"pipeline": REPORT, "sources": sources}).json()["id"]
    validation = client.post(RUNS, json={"binding_id": candidate, "kind": "validation", "request_id": str(uuid4())})
    finish(installation, client, validation.json())
    assert reconcile_once(installation) == []
    select_policy(client, REPORT, selection(candidate, 1))
    (automatic,) = reconcile_once(installation)
    status = history(client)[0]
    assert status["policy"]["decision"]["binding_changed"] and status["policy"]["revision"] == 2
    assert "raw.factory_work_orders" not in status["policy"]["inputs"]
    finish(installation, client, {"id": automatic})
    assert client.get(f"{PUBLISHED}/{REPORT}").json()["binding_id"] == candidate


def test_worker_plans_while_ingestion_is_busy(client, installation, factory, monkeypatch):
    enable(client, factory, REPORT)
    old = publications(client)
    deliver(client, installation)
    submitted = Event()

    def plan(installed, modes):
        assert modes == {"on_change"}
        if reconcile_once(installed, modes=modes):
            submitted.set()

    def busy_sync(_installation):
        assert submitted.wait(timeout=10), "The planner did not submit while ingestion was busy"
        return False

    class Idle(Exception):
        pass

    def stop_when_idle(_seconds):
        raise Idle

    monkeypatch.setenv("ONTOLOGY_REFRESH_ON_CHANGE", "1")
    monkeypatch.setattr(process, "Installation", lambda **kwargs: installation)
    monkeypatch.setattr(process, "reconcile_once", plan)
    monkeypatch.setattr(process, "sync_once", busy_sync)
    monkeypatch.setattr(process, "sleep", stop_when_idle)
    with pytest.raises(Idle):
        process.main()
    assert publications(client)[REPORT] != old[REPORT]
    assert len([item for item in history(client) if item["cause"] == "on_change"]) == 1
