"""Assess published snapshots separately from attempts to replace them."""

from datetime import datetime
from graphlib import TopologicalSorter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.iceberg import is_publication
from ontology.model import Binding, PipelineDefinition, Snapshot
from src.lib.installation import Installation
from src.models.ontology.model import OntologyBinding, OntologyRun, OntologySyncRun
from src.models.ontology.registry import OntologyRunKind as Kind
from src.models.ontology.registry import OntologyRunStatus as Status
from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.readiness import Freshness, PipelineReadiness, PublishedRun, RefreshAttempt, SourceDelivery, State
from src.schemas.ontology.refresh import RefreshPolicyStatus
from src.schemas.ontology.sources import PinnedSource
from src.services.ontology.refresh.planner import SourceState
from src.services.ontology.run.sources import pinned_sources


def worst(states: list[State]) -> State:
    for state in ("unavailable", "stale", "degraded"):
        if state in states:
            return state
    return "ready"


def latest_refreshes(session: Session, catalog: str) -> dict[str, RefreshAttempt]:
    """Validation and replay cannot displace the last actual refresh attempt."""
    query = (
        select(
            OntologyBinding.pipeline,
            OntologyRun.id.label("run_id"),
            OntologyRun.binding_id,
            OntologyRun.status,
            OntologyRun.created_at,
            OntologyRun.finished_at,
            OntologyRun.retry_at,
        )
        .join(OntologyRun.binding)
        .where(OntologyRun.catalog == catalog, OntologyBinding.catalog == catalog, OntologyRun.kind == Kind.REFRESH)
        .distinct(OntologyBinding.pipeline)
        .order_by(OntologyBinding.pipeline, OntologyRun.id.desc())
    )
    return {row.pipeline: RefreshAttempt.model_validate(row, from_attributes=True) for row in session.execute(query)}


def delivery_times(
    session: Session, catalog: str, runs: dict[str, OntologyRun], sources: dict[str, SourceState]
) -> dict[tuple[str, str, int], datetime]:
    """Only look up historical deliveries for pins that have fallen behind the checkpoint."""
    times = {}
    older = {}
    for run in runs.values():
        for table, pin in run.inputs.items():
            if is_publication(table):
                continue
            key = (table, pin["uuid"], pin["snapshot_id"])
            source = sources.get(table)
            if source and source.checkpoint and source.checkpoint.model_dump() == pin and source.last_success:
                times[key] = source.last_success
            elif not source or source.sync:
                older[key] = pin
    if older:
        query = select(OntologySyncRun.output, OntologySyncRun.finished_at).where(
            OntologySyncRun.catalog == catalog, OntologySyncRun.status == Status.SUCCEEDED, OntologySyncRun.output.in_(older.values())
        )
        for output, finished in session.execute(query):
            times[output["table"], output["uuid"], output["snapshot_id"]] = finished
    return times


def strictest_limit(first: int | None, second: int | None) -> int | None:
    return min(first, second) if first and second else first or second


def _freshness(now: datetime, timestamp: datetime | None, limit: int | None) -> tuple[float | None, Freshness]:
    if timestamp is None:
        return None, "unknown"
    age = max(0, (now - timestamp).total_seconds())
    if limit is None:
        return age, "unlimited"
    return age, "expired" if age > limit else "current"


def _delivery(
    pin: Snapshot, source: SourceState | None, delivered: datetime | None, limit: int | None, now: datetime, evidence: PinnedSource | None
) -> SourceDelivery:
    definition = evidence.definition if evidence else None
    if definition:
        limit = strictest_limit(limit, definition.max_delivery_age_seconds)
    age, freshness = _freshness(now, delivered, limit)
    cutoff = evidence.complete_through if evidence else None
    coverage_age, coverage = _freshness(now, cutoff, definition.max_coverage_age_seconds if definition else None)
    checkpoint = source.checkpoint if source else None
    blocker = None
    if not source:
        blocker = "uninstalled_source"
    elif source.blocker:
        if source.blocker.reason != "static_source":
            blocker = source.blocker.reason
    elif not checkpoint:
        blocker = "missing_checkpoint"
    return SourceDelivery(
        snapshot=SnapshotRead.to_snapshot_read(pin),
        delivered_at=delivered,
        age_seconds=age,
        max_age_seconds=limit,
        connection=source.connection if source else None,
        sync=source.sync if source else None,
        last_completed_sync_run_id=source.last_completed_run_id if source else None,
        last_success_at=source.last_success if source else None,
        checkpoint=SnapshotRead.to_snapshot_read(checkpoint) if checkpoint else None,
        advanced=checkpoint is not None and pin != checkpoint,
        blocker=blocker,
        freshness=freshness,
        definition=definition,
        table_replaced=definition is not None and definition.table_uuid != pin.uuid,
        complete_through=cutoff,
        coverage_age_seconds=coverage_age,
        coverage_freshness=coverage,
    )


def _state(
    run: OntologyRun,
    attempt: RefreshAttempt | None,
    policy: RefreshPolicyStatus | None,
    deliveries: dict[str, SourceDelivery],
) -> State:
    for delivery in deliveries.values():
        if delivery.table_replaced or (delivery.max_age_seconds and delivery.freshness == "unknown"):
            return "unavailable"
        if delivery.definition and delivery.definition.max_coverage_age_seconds and delivery.coverage_freshness == "unknown":
            return "unavailable"
    if any("expired" in (d.freshness, d.coverage_freshness) for d in deliveries.values()):
        return "stale"
    if any(d.blocker or d.advanced for d in deliveries.values()):
        return "degraded"
    if attempt and attempt.run_id > run.id and (attempt.status in (Status.FAILED, Status.CANCELLED) or attempt.retry_at):
        return "degraded"
    if policy and policy.decision.state in ("blocked", "waiting", "ready"):
        return "degraded"
    return "ready"


def assess_pipelines(
    session: Session,
    installation: Installation,
    now: datetime,
    runs: dict[str, OntologyRun],
    attempts: dict[str, RefreshAttempt],
    sources: dict[str, SourceState],
    policies: dict[str, RefreshPolicyStatus],
) -> dict[str, PipelineReadiness]:
    """Propagate failures along publication dependencies, independent of refresh scheduling."""
    times = delivery_times(session, installation.name, runs, sources)
    evidence = pinned_sources(session, [run.id for run in runs.values()])
    names = (installation.pipeline_definitions.keys() - installation.retired) | runs.keys() | policies.keys() | attempts.keys()
    # Before its first run a pipeline has no binding, so only its links are known.
    bindings = {name: Binding(pipeline=name, sources=runs[name].binding.sources if name in runs else {}) for name in sorted(names)}
    upstream = {name: installation.upstream(binding) for name, binding in bindings.items()}
    graph = {name: sorted(set(parents.values())) for name, parents in upstream.items()}
    reports = {}
    for name in TopologicalSorter(graph).static_order():
        run, policy, attempt = runs.get(name), policies.get(name), attempts.get(name)
        publication = None
        deliveries = {}
        missing = []
        changed = set()
        definition_changed = False
        state = "unavailable"
        if run:
            publication = PublishedRun(
                run_id=run.id, binding_id=run.binding_id, snapshot_id=str(run.output["snapshot_id"]), finished_at=run.finished_at
            )
            definition = PipelineDefinition.model_validate(run.binding.pipeline_definition)
            missing = sorted(key for key, item in definition.inputs.items() if item.optional and key not in run.binding.sources)
            links = set(installation.link_input_keys(name).values())
            definition_changed = (
                definition != installation.pipeline_definitions.get(name) or {key for key in run.inputs if key.startswith("link:")} != links
            )
            for key, parent in upstream[name].items():
                if parent not in runs or runs[parent].output != run.inputs.get(key):
                    changed.add(parent)
            limits = policy.max_input_age_seconds if policy and policy.binding_id == run.binding_id else {}
            for table, data in sorted(run.inputs.items()):
                if is_publication(table):
                    continue
                pin = Snapshot.model_validate(data)
                delivered = times.get((table, pin.uuid, pin.snapshot_id))
                deliveries[table] = _delivery(pin, sources.get(table), delivered, limits.get(table), now, evidence.get(run.id, {}).get(table))
            states = [_state(run, attempt, policy, deliveries), *(reports[parent].state for parent in graph[name])]
            if definition_changed:
                states.append("unavailable")
            if changed:
                states.append("stale")
            if missing:
                states.append("degraded")
            state = worst(states)
        reports[name] = PipelineReadiness(
            state=state,
            publication=publication,
            latest_refresh=attempt,
            policy_decision=policy.decision if policy else None,
            sources=deliveries,
            parents=graph[name],
            changed_parents=sorted(changed),
            missing_optional_inputs=missing,
            definition_changed=definition_changed,
        )
    return reports
