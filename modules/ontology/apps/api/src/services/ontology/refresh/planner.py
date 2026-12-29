"""Plan refreshes from one immutable view of bindings, checkpoints and publications."""

from dataclasses import dataclass, field
from datetime import datetime
from graphlib import CycleError, TopologicalSorter

from ontology.iceberg import raw_tables
from ontology.model import Binding, Snapshot
from src.schemas.ontology.refresh import RefreshBlocker, RefreshDecision


@dataclass(frozen=True)
class SourceState:
    checkpoint: Snapshot | None
    blocker: RefreshBlocker | None = None
    last_success: datetime | None = None
    connection: str | None = None
    sync: str | None = None
    last_completed_run_id: int | None = None


@dataclass(frozen=True)
class RunEvidence:
    id: int
    binding_id: int
    runtime_config: dict
    inputs: dict[str, Snapshot]
    output: Snapshot | None = None


@dataclass(frozen=True)
class Target:
    binding_id: int
    binding: Binding
    runtime_config: dict | None
    endpoints: dict[str, str]
    publication: RunEvidence | None = None
    active_run_id: int | None = None
    stopped: RunEvidence | None = None
    verified: bool = True
    blockers: tuple[RefreshBlocker, ...] = ()
    # The pipeline's own previous result. It never makes a new refresh necessary.
    history: dict[str, Snapshot] = field(default_factory=dict)


def selected_inputs(target: Target, targets: dict[str, Target], sources: dict[str, SourceState]) -> dict[str, Snapshot]:
    """Return only real committed pins, including when some required inputs are unavailable."""
    inputs = dict(target.history)
    for table in raw_tables(target.binding):
        source = sources.get(table)
        if source and source.checkpoint is not None:
            inputs[table] = source.checkpoint
    for key, parent in target.endpoints.items():
        publication = targets[parent].publication
        if publication and publication.output:
            inputs[key] = publication.output
    return inputs


def plan_refreshes(
    targets: dict[str, Target], sources: dict[str, SourceState], changed_tables: frozenset[str] = frozenset()
) -> list[RefreshDecision]:
    """Simulated updates propagate through publication edges without fabricating a snapshot."""
    graph = {name: sorted(set(targets[name].endpoints.values())) for name in sorted(targets)}
    for name, parents in graph.items():
        missing = set(parents) - targets.keys()
        if missing:
            raise ValueError(f"{name} requires a binding for {', '.join(sorted(missing))}")
    decisions: dict[str, RefreshDecision] = {}
    try:
        for name in TopologicalSorter(graph).static_order():
            decisions[name] = _decide(targets[name], targets, sources, decisions, changed_tables)
    except CycleError as exc:
        raise ValueError(f"Refresh dependency cycle: {' -> '.join(exc.args[1])}") from exc
    return list(decisions.values())


def _decide(
    target: Target,
    targets: dict[str, Target],
    sources: dict[str, SourceState],
    decisions: dict[str, RefreshDecision],
    simulated: frozenset[str],
) -> RefreshDecision:
    """An endpoint must be current for its own selected inputs before a child can run."""
    name = target.binding.pipeline
    published = target.publication
    previous = published.inputs if published else {}
    raw = raw_tables(target.binding)
    affected = set(raw).intersection(simulated)
    blockers = list(target.blockers)
    inputs = selected_inputs(target, targets, sources)
    for table in raw:
        source = sources.get(table)
        if source is None:
            blockers.append(RefreshBlocker(reason="uninstalled_source", dependency=table))
            continue
        if source.blocker:
            blockers.append(source.blocker)
        elif source.checkpoint is None:
            blockers.append(RefreshBlocker(reason="missing_checkpoint", dependency=table))

    parents = {}
    waiting = []
    changed_parents = set()
    for parent in sorted(set(target.endpoints.values())):
        decision = decisions[parent]
        parents[parent] = decision.published_run_id
        affected.update(decision.affected_by)
        if decision.state == "blocked":
            blockers.append(RefreshBlocker(reason="blocked_parent", dependency=parent))
        elif decision.state != "current":
            waiting.append(parent)
    for key, parent in target.endpoints.items():
        if key in inputs and previous.get(key) != inputs[key]:
            changed_parents.add(parent)

    changed = [table for table in raw if table in simulated or (table in inputs and previous.get(table) != inputs[table])]
    binding_changed = published is None or published.binding_id != target.binding_id
    runtime_changed = published is not None and published.runtime_config != target.runtime_config
    needs_refresh = binding_changed or runtime_changed or bool(changed or changed_parents)
    if not target.verified:
        blockers.append(RefreshBlocker(reason="unverified_binding", dependency=name))
    if target.runtime_config is None:
        blockers.append(RefreshBlocker(reason="runtime_unavailable", dependency=name))

    stopped = target.stopped
    if (
        stopped
        and not affected
        and not waiting
        and needs_refresh
        and target.active_run_id is None
        and stopped.binding_id == target.binding_id
        and stopped.runtime_config == target.runtime_config
        and stopped.inputs == inputs
    ):
        blockers.append(RefreshBlocker(reason="stopped_refresh", dependency=str(stopped.id)))

    if blockers:
        state = "blocked"
    elif target.active_run_id is not None:
        state = "running"
    elif waiting:
        state = "waiting"
    else:
        state = "ready" if needs_refresh else "current"
    return RefreshDecision(
        pipeline=name,
        binding_id=target.binding_id,
        published_run_id=published.id if published else None,
        active_run_id=target.active_run_id,
        state=state,
        tables=raw,
        parents=parents,
        affected_by=sorted(affected),
        changed_tables=changed,
        changed_parents=sorted(changed_parents),
        binding_changed=binding_changed,
        runtime_changed=runtime_changed,
        waiting_for=waiting,
        blockers=blockers,
    )
