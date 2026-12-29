"""Persist explicit policy revisions without creating jobs or modifying publications."""

import json
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import and_, func, select, text, update
from sqlalchemy.orm import Session

from ontology.model import PUBLISHED, Snapshot
from src.lib.db.pagination import Page, get_before_id, to_page
from src.lib.db.session import DbSession
from src.models.ontology.model import OntologyRefreshDecision, OntologyRefreshPolicy, OntologyRun
from src.models.ontology.population import Selection
from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.refresh import (
    RefreshDecisionRead,
    RefreshPolicyRead,
    RefreshPolicyStatus,
    RefreshPolicyWrite,
    RefreshSelection,
)
from src.services.ontology.management.store import active_id
from src.services.ontology.pipeline.catalog import require_active

from .planner import SourceState
from .service import RefreshService, RefreshServiceDep, upstream_policies


def _settings(selection: RefreshSelection) -> dict:
    """Compare just the FDE's settings, independent of revision and clock fields."""
    return selection.model_dump(include=set(RefreshSelection.model_fields))


def _revision(pipeline: str, body: RefreshPolicyWrite, previous: RefreshPolicyRead | None, now: datetime) -> RefreshPolicyRead:
    """An interval starts on activation, resume, binding replacement or cadence change."""
    if not body.enabled:
        if previous is None:
            raise HTTPException(409, "Activate the policy before pausing it")
        if _settings(previous) | {"enabled": False} != _settings(body):
            raise HTTPException(422, "A pause must preserve the selected binding and settings")
    restart = (
        previous is None
        or not previous.enabled
        or previous.binding_id != body.binding_id
        or previous.mode != body.mode
        or previous.interval_seconds != body.interval_seconds
    )
    next_due = None
    if body.enabled and body.interval_seconds:
        next_due = now + timedelta(seconds=body.interval_seconds) if restart else previous.next_due
    return RefreshPolicyRead(
        **_settings(body),
        pipeline=pipeline,
        revision=body.expected_revision + 1,
        activated_at=now if restart else previous.activated_at,
        next_due=next_due,
        updated_at=now,
    )


class RefreshPolicyService:
    def __init__(self, session: Session, planner: RefreshService):
        self.session = session
        self.planner = planner
        self.catalog = planner.catalog

    def get_policies(self) -> list[RefreshPolicyStatus]:
        self.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        return list(self.planner.assess(self._policies(), self._now()).values())

    def assess(self, now: datetime, current: dict[str, OntologyRun], sources: dict[str, SourceState]) -> dict[str, RefreshPolicyStatus]:
        """Reuse the publication and checkpoint inventory of a read-only assessment."""
        decisions = self.planner.evaluate(self._policies(), now, current=current, sources=sources)
        return {name: item.status for name, item in decisions.items()}

    def get_decisions(self, pipeline: str | None, limit: int, cursor: str | None) -> Page[RefreshDecisionRead]:
        fingerprint = json.dumps(["refresh-decisions", self.catalog, pipeline])
        before = get_before_id(cursor, fingerprint)
        query = (
            select(
                OntologyRefreshDecision.id,
                OntologyRefreshDecision.cause,
                OntologyRefreshDecision.scheduled_for,
                OntologyRefreshDecision.slot_status,
                OntologyRefreshDecision.run_id,
                OntologyRefreshDecision.recorded_at,
                OntologyRefreshDecision.policy,
                OntologyRun.status.label("run_status"),
                OntologyRun.retry_at,
            )
            .outerjoin(OntologyRun, and_(OntologyRun.catalog == self.catalog, OntologyRun.id == OntologyRefreshDecision.run_id))
            .where(OntologyRefreshDecision.catalog == self.catalog)
        )
        if pipeline is not None:
            query = query.where(OntologyRefreshDecision.pipeline == pipeline)
        if before is not None:
            query = query.where(OntologyRefreshDecision.id < before)
        rows = self.session.execute(query.order_by(OntologyRefreshDecision.id.desc()).limit(limit + 1)).mappings()
        items = [RefreshDecisionRead.model_validate(row, strict=False) for row in rows]
        return to_page(items, limit, fingerprint)

    def amend_policy(self, pipeline: str, body: RefreshPolicyWrite) -> RefreshPolicyStatus:
        self.lock_selection(pipeline, body.binding_id)
        if active_id(self.session, self.catalog, shared=True) != self.planner.installation.model_revision:
            raise HTTPException(409, "Ontology changed during policy review. Reload the selection.")
        if body.enabled and pipeline in self.planner.installation.managed:
            require_active(self.session, self.catalog, self.planner.installation.pipeline_definitions[pipeline])
        if body.enabled:
            self._check_selection(pipeline, body.binding_id)
        policies = self._policies(pipeline, body.binding_id)
        previous = policies.get(pipeline)
        if body.expected_revision != (previous.revision if previous else 0):
            raise HTTPException(409, f"Refresh policy revision changed for {pipeline}")

        now = self._now()
        if previous and _settings(previous) == _settings(body):
            return self.planner.assess(policies, now)[pipeline]

        policy = _revision(pipeline, body, previous, now)
        policies[pipeline] = policy
        status = self.planner.assess(policies, now)[pipeline]
        if policy.enabled:
            self._validate_activation(status, policies, previous)
        if previous is None:
            cause = "activated"
        elif not policy.enabled:
            cause = "paused"
        elif not previous.enabled:
            cause = "resumed"
        else:
            cause = "updated"

        self.record(status, previous, cause)
        self.session.commit()
        return status

    def record(self, status: RefreshPolicyStatus, previous: RefreshPolicyRead | None, cause: str) -> None:
        """Save the policy and decision in the caller's transaction."""
        pipeline = status.pipeline
        policy = RefreshPolicyRead.model_validate(status.model_dump(exclude={"decision", "inputs"}))
        now = policy.updated_at
        if previous and previous.mode == "interval":
            self.session.execute(
                update(OntologyRefreshDecision)
                .where(
                    OntologyRefreshDecision.catalog == self.catalog,
                    OntologyRefreshDecision.pipeline == pipeline,
                    OntologyRefreshDecision.revision == previous.revision,
                    OntologyRefreshDecision.slot_status == "pending",
                )
                .values(slot_status="superseded")
            )
        self.session.merge(OntologyRefreshPolicy(catalog=self.catalog, next_check=policy.next_due or now, **policy.model_dump()))
        self.session.add(
            OntologyRefreshDecision(
                catalog=self.catalog,
                pipeline=pipeline,
                revision=policy.revision,
                cause=cause,
                recorded_at=now,
                policy=status.model_dump(mode="json"),
            )
        )

    @staticmethod
    def _validate_activation(status: RefreshPolicyStatus, policies: dict[str, RefreshPolicyRead], previous: RefreshPolicyRead | None) -> None:
        decision = status.decision
        if unknown := status.max_input_age_seconds.keys() - set(decision.tables):
            raise HTTPException(422, f"Age limits must refer to bound sources: {', '.join(sorted(unknown))}")
        if decision.active_run_id and (not previous or previous.binding_id != status.binding_id):
            raise HTTPException(409, f"Wait for refresh {decision.active_run_id} before selecting a binding")
        for parent in decision.parents:
            if not policies[parent].enabled:
                raise HTTPException(409, f"Enable the endpoint policy for {parent} first")
        for issue in decision.blockers:
            # A temporary failure can hold a valid selection until the source or parent recovers.
            if issue.reason not in {"expired_input", "sync_failed", "blocked_parent", "stopped_refresh"}:
                raise HTTPException(409, f"{issue.reason}: {issue.dependency}")
        if missing := set(decision.tables) - status.inputs.keys():
            raise HTTPException(409, f"Missing checkpoint: {', '.join(sorted(missing))}")

    def lock_selection(self, pipeline: str, binding_id: int) -> None:
        """Serialize first activation and manual submission even when no policy row exists yet."""
        # Acquire in stable order. Under READ COMMITTED the following reads see the previous holder's commit.
        # Versions share one lock because a new version may continue the previous result of an old one.
        for name in sorted({name.partition("@")[0] for name in self._dependencies(pipeline, binding_id)}):
            self.session.execute(select(func.pg_advisory_xact_lock(func.hashtext(self.catalog), func.hashtext(name))))

    def _check_selection(self, pipeline: str, binding_id: int) -> None:
        selection = self.session.get(Selection, (self.catalog, pipeline))
        if selection and selection.run_id is None and selection.binding_id is None:
            raise HTTPException(409, "This mapping was withdrawn. Restore it through an ontology change.")
        if selection and selection.binding_id not in (None, binding_id):
            raise HTTPException(409, "Review the replacement binding through an ontology change")

    def prepare_manual_refresh(self, pipeline: str, binding_id: int, inputs: dict[str, Snapshot], *, restart: bool = False) -> None:
        """Called under lock after projection. Allow explicit retries of the selected binding."""
        self._check_selection(pipeline, binding_id)
        policies = self._policies(pipeline, binding_id)
        if pipeline not in policies:
            return
        if policies[pipeline].binding_id != binding_id:
            raise HTTPException(409, f"Select binding {binding_id} in the refresh policy before publishing {pipeline}")
        status = self.planner.assess(policies, self._now())[pipeline]
        decision = status.decision
        if decision.active_run_id:
            raise HTTPException(409, f"Refresh {decision.active_run_id} is already active")
        for issue in decision.blockers:
            if issue.reason not in {"paused", "stopped_refresh"}:
                raise HTTPException(409, f"{issue.reason}: {issue.dependency}")
        if decision.waiting_for:
            raise HTTPException(409, f"Waiting for {', '.join(decision.waiting_for)}")
        planned = dict(status.inputs)
        if restart:
            planned.pop(PUBLISHED + pipeline.partition("@")[0], None)
        if planned != {name: SnapshotRead.to_snapshot_read(pin) for name, pin in inputs.items()}:
            raise HTTPException(409, "Required inputs changed during submission. Retry the refresh.")

        # A write to the locked row invalidates any overlapping repeatable-read snapshot.
        # A planner that started before this submission must see the run before it can enqueue.
        self.session.execute(
            update(OntologyRefreshPolicy)
            .where(OntologyRefreshPolicy.catalog == self.catalog, OntologyRefreshPolicy.pipeline == pipeline)
            .values(next_check=func.clock_timestamp())
        )

    def _dependencies(self, pipeline: str, binding_id: int) -> set[str]:
        return {pipeline, *upstream_policies(self.session, self.planner.installation, {pipeline: binding_id})}

    def _policies(self, pipeline: str | None = None, binding_id: int | None = None) -> dict[str, RefreshPolicyRead]:
        query = select(OntologyRefreshPolicy).where(OntologyRefreshPolicy.catalog == self.catalog)
        if pipeline is not None:
            # Writers serialize with worker claims. The advisory lock also covers first activation.
            query = (
                query.where(OntologyRefreshPolicy.pipeline.in_(self._dependencies(pipeline, binding_id)))
                .order_by(OntologyRefreshPolicy.pipeline)
                .with_for_update()
            )
        return {row.pipeline: RefreshPolicyRead.model_validate(row, from_attributes=True) for row in self.session.scalars(query)}

    def _now(self) -> datetime:
        return self.session.execute(select(func.clock_timestamp())).scalar_one()


def get_refresh_policy_service(session: DbSession, planner: RefreshServiceDep) -> RefreshPolicyService:
    return RefreshPolicyService(session, planner)


RefreshPolicyServiceDep = Annotated[RefreshPolicyService, Depends(get_refresh_policy_service)]
