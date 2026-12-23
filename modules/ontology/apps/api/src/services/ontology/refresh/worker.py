"""Reconcile enabled policies against committed ledger state. All execution stays in the run worker."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.models.ontology.model import OntologyRefreshDecision, OntologyRefreshPolicy
from src.models.ontology.registry import OntologyRunKind
from src.schemas.ontology.refresh import RefreshPolicyRead
from src.services.ontology.catalog.service import CatalogService
from src.services.ontology.management.store import installed
from src.services.ontology.publication.service import PublicationService
from src.services.ontology.run.queue import enqueue

from .service import Assessment, RefreshService

BATCH_SIZE = 32
RECHECK = timedelta(seconds=5)


def _claim(session: Session, catalog: str, now: datetime, modes: frozenset[str]) -> dict[str, OntologyRefreshPolicy]:
    query = (
        select(OntologyRefreshPolicy)
        .where(
            OntologyRefreshPolicy.catalog == catalog,
            OntologyRefreshPolicy.enabled,
            OntologyRefreshPolicy.mode.in_(modes),
            or_(OntologyRefreshPolicy.mode == "on_change", OntologyRefreshPolicy.next_due <= now),
            OntologyRefreshPolicy.next_check <= now,
        )
        .order_by(OntologyRefreshPolicy.next_check, OntologyRefreshPolicy.pipeline)
        .limit(BATCH_SIZE)
        .with_for_update(skip_locked=True)
    )
    return {row.pipeline: row for row in session.scalars(query)}


def _selections(session: Session, installation: Installation, claimed: dict[str, OntologyRefreshPolicy]) -> dict[str, RefreshPolicyRead]:
    """Only join-table outputs consume publications. Read both object policies even when locked, paused or on another cadence."""
    rows = dict(claimed)
    parents = {parent for name in claimed for parent in installation.link_endpoints(name).values()} - claimed.keys()
    if parents:
        query = select(OntologyRefreshPolicy).where(OntologyRefreshPolicy.catalog == installation.name, OntologyRefreshPolicy.pipeline.in_(parents))
        rows.update((row.pipeline, row) for row in session.scalars(query))
    return {name: RefreshPolicyRead.model_validate(row, from_attributes=True) for name, row in rows.items()}


def _last_decisions(session: Session, catalog: str, pipelines: set[str]) -> dict[str, OntologyRefreshDecision]:
    query = (
        select(OntologyRefreshDecision)
        .where(OntologyRefreshDecision.catalog == catalog, OntologyRefreshDecision.pipeline.in_(pipelines))
        .distinct(OntologyRefreshDecision.pipeline)
        .order_by(OntologyRefreshDecision.pipeline, OntologyRefreshDecision.id.desc())
    )
    return {row.pipeline: row for row in session.scalars(query)}


def _submit(session: Session, installation: Installation, assessment: Assessment) -> int:
    if assessment.runtime_config is None:
        raise ValueError("Ready policy has no resolved runtime")
    run_id = enqueue(
        session,
        catalog=installation.name,
        ontology_revision=installation.model_revision,
        binding_id=assessment.status.binding_id,
        request_id=uuid4(),
        kind=OntologyRunKind.REFRESH,
        runtime=assessment.runtime,
        runtime_config=assessment.runtime_config,
        inputs=assessment.inputs,
    )
    if run_id is None:
        raise RuntimeError("Automatic refresh request ID already in use")
    return run_id


def _interval(
    session: Session,
    installation: Installation,
    policy: OntologyRefreshPolicy,
    assessment: Assessment,
    previous: OntologyRefreshDecision | None,
    now: datetime,
) -> int | None:
    """Keep a single overdue slot open while dependencies or an earlier run are unfinished."""
    period = timedelta(seconds=policy.interval_seconds)
    due = policy.next_due.astimezone(UTC)
    latest = due + ((now - due) // period) * period
    if previous and previous.revision == policy.revision and previous.slot_status == "pending":
        record = previous
    else:
        record = OntologyRefreshDecision(
            catalog=policy.catalog,
            pipeline=policy.pipeline,
            revision=policy.revision,
            cause="interval",
            scheduled_for=latest,
            recorded_at=now,
        )
        session.add(record)

    # The stored assessment describes the slot being evaluated, before the clock advances.
    # PostgreSQL reloads a pending slot in the session time zone. Keep the recorded deadline stable across retries.
    record.policy = assessment.status.model_copy(update={"next_due": record.scheduled_for.astimezone(UTC)}).model_dump(mode="json")
    decision = assessment.status.decision
    if decision.state == "ready":
        record.run_id = _submit(session, installation, assessment)
        record.slot_status = "submitted"
    elif decision.state == "current":
        record.slot_status = "skipped"
    elif any(issue.reason == "stopped_refresh" for issue in decision.blockers):
        record.slot_status = "stopped"
    else:
        record.slot_status = "pending"
        policy.next_due = record.scheduled_for
        policy.next_check = now + RECHECK
        return None

    # A late evaluation covers every missed slot. Retain the activation anchor even after a long wait.
    policy.next_due = latest + period
    policy.next_check = policy.next_due
    return record.run_id


def _reconcile(session: Session, installation: Installation, now: datetime, modes: frozenset[str]) -> list[int]:
    catalog = installation.name
    claimed = _claim(session, catalog, now, modes)
    if not claimed:
        return []

    installation = installed(session, installation)
    planner = RefreshService(session, installation, PublicationService(session, CatalogService(installation)))
    assessments = planner.evaluate(_selections(session, installation, claimed), now)
    previous = _last_decisions(session, catalog, set(claimed))
    submitted = []
    for name, assessment in assessments.items():
        if name not in claimed:
            continue
        policy = claimed[name]
        if policy.mode == "interval":
            run_id = _interval(session, installation, policy, assessment, previous.get(name), now)
            if run_id is not None:
                submitted.append(run_id)
            continue

        policy.next_check = now + RECHECK
        status = assessment.status
        snapshot = status.model_dump(mode="json")
        run_id = None
        if status.decision.state == "ready":
            run_id = _submit(session, installation, assessment)
            submitted.append(run_id)
        elif name in previous and previous[name].policy == snapshot:
            continue
        session.add(
            OntologyRefreshDecision(
                catalog=catalog,
                pipeline=name,
                revision=policy.revision,
                cause="on_change" if run_id else "readiness",
                run_id=run_id,
                recorded_at=now,
                policy=snapshot,
            )
        )
    return submitted


def reconcile_once(
    installation: Installation, *, now: datetime | None = None, modes: frozenset[str] = frozenset({"on_change", "interval"})
) -> list[int]:
    """Commit each bounded batch with its pins, history and next check, or retry from a fresh snapshot."""
    for attempt in range(3):
        try:
            with Session(get_engine()) as session, session.begin():
                session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
                instant = now or session.execute(select(func.now())).scalar_one()
                return _reconcile(session, installation, instant.astimezone(UTC), modes)
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) != "40001" or attempt == 2:
                raise
