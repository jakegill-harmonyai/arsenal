'''Concurrent submissions, worker recovery and publication order.'''

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.execution import execute_run
from src.lib.db.session import get_engine
from src.models.ontology.model import OntologyRun
from src.services.ontology.run.attempt import LEASE, MAX_ATTEMPTS, REMOTE_UNCONFIRMED, RETRY_DELAY, RunAttemptService
from src.worker import execute_attempt, run_once

RUNS = "/ontology/runs"
CURRENT = "/ontology/publications/failures_by_site@1"


def claim(now=None):
    with Session(get_engine()) as session:
        return RunAttemptService(session, "local", now=now).amend_run_running()


def expire(run_id):
    '''Simulate a lost worker without waiting for its lease to time out.'''
    with Session(get_engine()) as session:
        session.get(OntologyRun, run_id).lease_until = datetime.now(UTC) - timedelta(minutes=1)
        session.commit()


def test_duplicate_submissions_and_paging(client, register, submit):
    '''Concurrent retries share a run and paging must not repeat it.'''
    first = register()
    second = register()
    body = {"binding_id": first, "request_id": str(uuid4())}
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: client.post(RUNS, json=body), range(3)))
    assert [r.status_code for r in responses] == [202] * 3
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(client.get(RUNS).json()["items"]) == 1
    assert client.post(RUNS, json={**body, "binding_id": second}).status_code == 409
    submit(second)
    page = client.get(f"{RUNS}?limit=1").json()
    assert page["has_more"] and page["items"][0]["binding_id"] == second
    params = {"cursor": page["next_cursor"]}
    assert client.get(RUNS, params=params).json()["items"][0]["binding_id"] == first
    assert client.get(RUNS, params={**params, "status": "queued"}).status_code == 400
    assert client.get("/ontology/bindings", params=params).status_code == 400
    assert client.get(f"{RUNS}?cursor=invalid").status_code == 400


def test_skip_locked_and_late_result(client, register, submit, installation):
    '''An older locked submission cannot block or displace a newer refresh.'''
    revision = register()
    older, newer = submit(revision), submit(revision)
    with Session(get_engine()) as session:
        session.scalar(select(OntologyRun).where(OntologyRun.id == older["id"]).with_for_update())
        first = claim()
        assert first.run_id == newer["id"]
    second = claim()
    assert second.run_id == older["id"]
    assert claim() is None
    assert execute_attempt(installation, first)
    assert execute_attempt(installation, second)
    assert client.get(CURRENT).json()["id"] == newer["id"]


def test_worker_recovery_after_candidate_write(client, register, submit, installation):
    '''A persisted candidate stays private until the current worker completes the run.'''
    run_id = submit(register())["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(lambda _: claim(), range(2)))
    assert attempts.count(None) == 1
    stale = next(attempt for attempt in attempts if attempt)
    with Session(get_engine()) as session:
        assert RunAttemptService(session, "local").amend_run_lease_until(stale)
    execute_run(installation.catalog, stale.manifest, installation.runtimes.resolve(stale.manifest.runtime, stale.manifest.pipeline))
    assert client.get(CURRENT).status_code == 404
    expire(run_id)
    current = claim()
    assert current.run_id == run_id and stale.claim_id != current.claim_id
    with Session(get_engine()) as session:
        service = RunAttemptService(session, "local")
        assert not service.amend_run_lease_until(stale)
        assert not service.end_run(stale)
    assert execute_attempt(installation, current)
    publication = client.get(CURRENT).json()
    assert publication["attempt"] == 2
    assert publication["output"]["table"] != stale.manifest.output.table


def test_queue_and_worker_cancellation(client, register, submit, installation):
    '''Cancellation prevents publication before and after a worker claims the run.'''
    revision = register()
    queued = submit(revision)
    assert client.post(f"{RUNS}/{queued['id']}/cancel").json()["status"] == "cancelled"
    assert not run_once(installation)
    active = submit(revision)
    attempt = claim()
    assert client.post(f"{RUNS}/{active['id']}/cancel").json()["status"] == "cancelled"
    assert not execute_attempt(installation, attempt)
    assert client.get(CURRENT).status_code == 404
    assert client.get(f"{RUNS}/{active['id']}/rows").status_code == 409


def test_worker_recovery_has_an_attempt_limit(client, register, submit):
    '''Repeated worker loss must eventually produce a terminal failure.'''
    run_id = submit(register())["id"]
    for _ in range(MAX_ATTEMPTS):
        assert claim().run_id == run_id
        expire(run_id)
    assert claim() is None
    assert client.get(f"{RUNS}/{run_id}").json()["status"] == "failed"


def temporary_failure(attempt, instant):
    with Session(get_engine()) as session:
        return RunAttemptService(session, "local", now=instant).end_run(attempt, "Timeout", transient=True)


def test_transient_failure_and_lease_expiry_share_one_budget(client, register, submit):
    run = submit(register())
    instant = datetime.now(UTC)
    first = claim(instant)
    assert temporary_failure(first, instant)
    due = instant + RETRY_DELAY
    assert datetime.fromisoformat(client.get(f"{RUNS}/{run['id']}").json()["retry_at"]) == due
    assert claim(due - timedelta(microseconds=1)) is None
    second = claim(due)
    assert not temporary_failure(first, due)
    recovery = due + LEASE
    third = claim(recovery)
    assert len({first.claim_id, second.claim_id, third.claim_id}) == MAX_ATTEMPTS
    assert not temporary_failure(second, recovery)
    assert temporary_failure(third, recovery)
    assert claim(recovery + LEASE) is None
    failed = client.get(f"{RUNS}/{run['id']}").json()
    assert failed["status"] == "failed" and failed["attempt"] == MAX_ATTEMPTS and failed["retry_at"] is None
    assert failed["request_id"] == run["request_id"] and failed["inputs"] == run["inputs"]


def test_delay_does_not_starve_other_jobs_and_cancellation_revokes_retry(client, register, submit, installation):
    binding = register()
    run = submit(binding)
    instant = datetime.now(UTC)
    assert temporary_failure(claim(instant), instant)
    other = submit(binding)
    next_job = claim(instant)
    assert next_job.run_id == other["id"]
    assert execute_attempt(installation, next_job)
    due = instant + RETRY_DELAY
    second = claim(due)
    assert temporary_failure(second, due)
    waiting = client.get(f"{RUNS}/{run['id']}").json()
    assert datetime.fromisoformat(waiting["retry_at"]) == due + 2 * RETRY_DELAY
    cancelled = client.post(f"{RUNS}/{run['id']}/cancel").json()
    assert cancelled["status"] == "cancelled" and cancelled["retry_at"] is None
    assert not temporary_failure(second, due)
    assert claim(due + LEASE) is None
    assert client.get(CURRENT).json()["id"] == other["id"]


@pytest.mark.parametrize("failure", [ValueError("invalid schema"), PermissionError("denied"), FileNotFoundError("missing snapshot")])
def test_permanent_errors_do_not_retry(client, installation, register, submit, monkeypatch, failure):
    run = submit(register())

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr("src.worker.execute_run", fail)
    assert run_once(installation)
    status = client.get(f"{RUNS}/{run['id']}").json()
    assert status["status"] == "failed" and status["attempt"] == 1 and status["retry_at"] is None
    assert claim(datetime.now(UTC) + LEASE) is None


@pytest.mark.parametrize("expired", [False, True])
def test_ambiguous_job_is_never_submitted_twice(client, register, submit, expired, monkeypatch):
    run = submit(register())
    monkeypatch.setattr("src.services.ontology.run.attempt.can_resubmit", lambda engine: False)
    instant = datetime.now(UTC)
    original = claim(instant)
    if not expired:
        assert temporary_failure(original, instant)
    assert claim(instant + LEASE) is None
    result = client.get(f"{RUNS}/{run['id']}").json()
    assert result["status"] == "failed" and result["error"] == REMOTE_UNCONFIRMED
    assert result["retry_at"] is None and result["attempt"] == 1
