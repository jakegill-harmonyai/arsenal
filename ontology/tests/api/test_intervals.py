"""Fixed UTC slots, durable queue recovery and retries over real pinned snapshots."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from refresh_factory import DECISIONS, REPORT, RESULTS, RUNS, SYNCS, policies, select_policy, selection, upload
from sqlalchemy import text
from sqlalchemy.orm import Session

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from src import worker
from src.lib.db.installation import check_worker_schema, prepare_ledger
from src.lib.db.session import get_engine
from src.services.ontology.refresh.worker import RECHECK, reconcile_once
from src.services.ontology.run.attempt import RunAttemptService

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)
PERIOD = timedelta(minutes=1)


def activate(client, factory):
    policy = select_policy(client, REPORT, selection(factory[REPORT], mode="interval", interval_seconds=60))
    return datetime.fromisoformat(policy["next_due"])


def slots(client):
    result = client.get(DECISIONS, params={"pipeline": REPORT})
    assert result.status_code == 200, result.text
    return [item for item in result.json()["items"] if item["cause"] == "interval"]


def deliver(client, installation):
    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert worker.sync_once(installation)
    return next(item["checkpoint"] for item in client.get(SYNCS).json() if item["name"] == "results")


def race(installation, instant):
    with ThreadPoolExecutor(max_workers=2) as pool:
        batches = pool.map(lambda _: reconcile_once(installation, now=instant), range(2))
        return [run for batch in batches for run in batch]


def test_interval_misses_three_slots_once_and_skips_unchanged_inputs(client, installation, factory):
    due = activate(client, factory)
    assert reconcile_once(installation, now=due - timedelta(microseconds=1)) == []
    assert slots(client) == []
    assert race(installation, due) == []
    (skipped,) = slots(client)
    assert skipped["slot_status"] == "skipped" and skipped["run_id"] is None
    checkpoint = deliver(client, installation)
    get_engine().dispose()
    restart = due + 3 * PERIOD + timedelta(seconds=21)
    (request,) = race(installation, restart)
    submitted, unchanged = slots(client)
    assert unchanged == skipped
    assert submitted["slot_status"] == "submitted" and submitted["run_id"] == request
    assert datetime.fromisoformat(submitted["scheduled_for"]) == due + 3 * PERIOD
    assert submitted["policy"]["inputs"][RESULTS] == checkpoint
    assert datetime.fromisoformat(policies(client)[REPORT]["next_due"]) == due + 4 * PERIOD
    get_engine().dispose()
    assert race(installation, restart + RECHECK) == []
    assert worker.run_once(installation)
    assert slots(client)[0]["run_status"] == "succeeded"
    assert race(installation, due + 4 * PERIOD) == []
    assert slots(client)[0]["slot_status"] == "skipped"
    assert len(client.get(RUNS).json()["items"]) == len(factory) + 1


def test_interval_preserves_busy_slot_and_stops_cancelled_selection(client, installation, factory, submit):
    due = activate(client, factory)
    active = submit(factory[REPORT])
    newest = deliver(client, installation)
    assert race(installation, due) == []
    (pending,) = slots(client)
    assert pending["slot_status"] == "pending"
    assert pending["policy"]["decision"]["active_run_id"] == active["id"]
    assert worker.run_once(installation)
    (followup,) = race(installation, due + RECHECK)
    (claimed,) = slots(client)
    assert claimed["id"] == pending["id"] and claimed["run_id"] == followup
    assert claimed["policy"]["inputs"][RESULTS] == newest
    assert client.post(f"{RUNS}/{followup}/cancel").status_code == 200
    assert race(installation, due + PERIOD) == []
    stopped, cancelled = slots(client)
    assert cancelled["run_status"] == "cancelled"
    assert stopped["slot_status"] == "stopped"
    assert not worker.run_once(installation)
    deliver(client, installation)
    assert len(race(installation, due + 2 * PERIOD)) == 1


def test_retry_after_candidate_write_keeps_original_snapshot_across_restart(client, installation, factory, monkeypatch):
    due = activate(client, factory)
    original = deliver(client, installation)
    (request,) = reconcile_once(installation, now=due)
    first_run = client.get(f"{RUNS}/{request}").json()
    execute = worker.execute_run
    outputs = []

    def lost_response(catalog, manifest, config, **options):
        execute(catalog, manifest, config, **options)
        outputs.append(manifest.output.table)
        raise TimeoutError("private storage diagnostics")

    with monkeypatch.context() as patch:
        patch.setattr(worker, "execute_run", lost_response)
        assert worker.run_once(installation)
    waiting = client.get(f"{RUNS}/{request}").json()
    assert waiting["status"] == "queued" and waiting["finished_at"] is None and waiting["output"] is None
    assert "private" not in waiting["error"]
    assert slots(client)[0]["retry_at"] == waiting["retry_at"]
    retry = datetime.fromisoformat(waiting["retry_at"])
    latest = deliver(client, installation)
    assert latest != original
    get_engine().dispose()

    def claim(instant):
        with Session(get_engine()) as session:
            return RunAttemptService(session, installation.name, now=instant).amend_run_running()

    assert claim(retry - timedelta(microseconds=1)) is None
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(claim, [retry, retry]))
    (attempt,) = [item for item in attempts if item is not None]
    assert attempt.run_id == request and attempt.number == 2
    assert worker.execute_attempt(installation, attempt)
    completed = client.get(f"{RUNS}/{request}").json()
    assert completed["request_id"] == first_run["request_id"]
    assert completed["status"] == "succeeded" and completed["retry_at"] is None and completed["error"] is None
    assert completed["inputs"] == first_run["inputs"] and completed["inputs"][RESULTS] == original
    assert completed["output"]["table"] != outputs[0]
    assert slots(client)[0]["run_status"] == "succeeded"
    replay = client.post(f"{RUNS}/{request}/replay", json={"request_id": str(uuid4())}).json()
    assert worker.run_once(installation)
    def site_rows(run_id):
        return sorted(client.get(f"{RUNS}/{run_id}/rows").json()["rows"], key=lambda row: row["site"])

    assert site_rows(replay["id"]) == site_rows(request)
    (followup,) = reconcile_once(installation, now=due + PERIOD)
    assert client.get(f"{RUNS}/{followup}").json()["inputs"][RESULTS] == latest


def test_interval_upgrade_keeps_previous_policy_history_and_queued_work(client, installation, factory, submit):
    due = activate(client, factory)
    active = submit(factory[REPORT])
    engine = get_engine()
    with engine.begin() as db:
        db.exec_driver_sql("ALTER TABLE ontology_refresh_decisions DROP COLUMN scheduled_for, DROP COLUMN slot_status")
        db.exec_driver_sql("ALTER TABLE ontology_runs DROP COLUMN retry_at")
        db.exec_driver_sql("DROP INDEX ix_refresh_interval")
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(engine)
    for _ in range(2):
        prepare_ledger(engine, installation)
        check_worker_schema(engine)
    assert datetime.fromisoformat(policies(client)[REPORT]["next_due"]) == due
    assert len(client.get(DECISIONS).json()["items"]) == 1
    assert client.get(f"{RUNS}/{active['id']}").json() == active
    assert worker.run_once(installation)
    assert reconcile_once(installation, now=due) == []
    assert slots(client)[0]["slot_status"] == "skipped"


def test_worker_interval_switch_is_independent_of_on_change(client, installation, factory, monkeypatch):
    activate(client, factory)
    deliver(client, installation)
    # Move the anchor back two intervals to model a worker that starts after the first due slot.
    with get_engine().begin() as db:
        db.execute(
            text("""
            UPDATE ontology_refresh_policies
            SET activated_at = activated_at - interval '2 minutes',
                next_due = next_due - interval '2 minutes',
                next_check = next_check - interval '2 minutes'
            WHERE pipeline = :pipeline
        """),
            {"pipeline": REPORT},
        )
    monkeypatch.setenv("ONTOLOGY_REFRESH_ON_CHANGE", "1")
    assert not worker.run_once(installation)
    assert slots(client) == []
    monkeypatch.delenv("ONTOLOGY_REFRESH_ON_CHANGE")
    monkeypatch.setenv("ONTOLOGY_REFRESH_INTERVAL", "1")
    assert worker.run_once(installation)
    (decision,) = slots(client)
    assert decision["slot_status"] == "submitted" and decision["run_status"] == "succeeded"
    assert not worker.run_once(installation)
