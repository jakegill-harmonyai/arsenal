"""Transfer an approved schedule only when its source limits and dependencies remain valid."""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, select

from ontology.model import Binding
from src.models.ontology.model import OntologyBinding
from src.schemas.ontology.management import Definition, PolicyMigration, Review, pipeline_of
from src.schemas.ontology.refresh import RefreshPolicyRead, RefreshPolicyStatus, RefreshSelection
from src.services.ontology.publication.service import PublicationService
from src.services.ontology.readiness.pipelines import delivery_times
from src.services.ontology.refresh.policy import RefreshPolicyService
from src.services.ontology.refresh.service import RefreshService

from .candidates import Candidates


def _roles(row: OntologyBinding):
    """Identify primary and lookup deliveries by their logical inputs and assignments."""
    roles = defaultdict(set)
    for name, source in Binding(pipeline=row.pipeline, sources=row.sources).sources.items():
        roles[source.table].add((name, ()))
        for lookup in source.lookups:
            roles[lookup.table].add((name, tuple(sorted(lookup.columns))))
    return roles


def _limits(old: OntologyBinding, new: OntologyBinding, limits: dict[str, int]) -> dict[str, int]:
    previous, following = _roles(old), _roles(new)
    result = {}
    for table, limit in limits.items():
        matches = [name for name, roles in following.items() if roles == previous[table]]
        if len(matches) != 1 or matches[0] in result:
            raise ValueError(f"{old.pipeline}: cannot transfer the freshness limit for {table}. Review the policy.")
        result[matches[0]] = limit
    return result


def _moves(base: Definition, proposal: Definition) -> dict[str, str]:
    moves = {}
    for old, new in [(base.object_mappings, proposal.object_mappings), (base.link_mappings, proposal.link_mappings)]:
        for key in old.keys() & new.keys():
            moves[pipeline_of(old[key])] = pipeline_of(new[key])
    return moves


@dataclass
class SchedulePlan:
    updates: list[tuple[RefreshPolicyStatus, RefreshPolicyRead | None, str]] = field(default_factory=list)
    revisions: dict[str, int] = field(default_factory=dict)

    def apply(self, candidates: Candidates):
        planner = RefreshService(candidates.session, candidates.view, PublicationService(candidates.session, candidates.catalog))
        writer = RefreshPolicyService(candidates.session, planner)
        for status, previous, cause in self.updates:
            writer.record(status, previous, cause)

    def review(self, review: Review, candidates: Candidates, base: Definition, proposal: Definition):
        session = candidates.session
        moves = _moves(base, proposal)
        before = {name: RefreshPolicyRead.model_validate(row, from_attributes=True) for name, row in candidates.policies.items()}
        policies = before.copy()
        now = session.scalar(select(func.clock_timestamp()))
        changed = {}
        scope = candidates.needed | candidates.removed
        for name in sorted(scope & before.keys()):
            old = before[name]
            target = moves.get(name, name)
            if target not in candidates.rows:
                if old.enabled:
                    raise ValueError(f"{name}: pause the policy before removing its output.")
                continue
            row = candidates.rows[target]
            if old.binding_id == row.id:
                continue
            if name != target and name not in candidates.removed:
                raise ValueError(f"{name}: cannot transfer a schedule still in use.")
            if target in changed:
                raise ValueError(f"{target}: conflicting schedule replacements.")
            limits = _limits(session.get(OntologyBinding, old.binding_id), row, old.max_input_age_seconds)
            prior = before.get(target)
            replacement = old.model_copy(
                update={
                    "pipeline": target,
                    "revision": prior.revision + 1 if prior else 1,
                    "binding_id": row.id,
                    "max_input_age_seconds": limits,
                    "updated_at": now,
                }
            )
            if name != target:
                if prior:
                    settings = replacement.model_dump(include=set(RefreshSelection.model_fields)) | {"enabled": False}
                    if settings != prior.model_dump(include=set(RefreshSelection.model_fields)):
                        raise ValueError(f"{target}: destination already has a conflicting policy.")
                if old.enabled:
                    policies[name] = old.model_copy(
                        update={
                            "revision": old.revision + 1,
                            "enabled": False,
                            "updated_at": now,
                            "next_due": None,
                        }
                    )
                    changed[name] = "paused"
            policies[target] = replacement
            changed[target] = "activated" if prior is None else "resumed" if replacement.enabled and not prior.enabled else "updated"
            review.policy_migrations.append(
                PolicyMigration(
                    pipeline=name,
                    revision=old.revision,
                    replacement=target,
                    binding_id=row.id,
                    enabled=old.enabled,
                    mode=old.mode,
                    interval_seconds=old.interval_seconds,
                    max_input_age_seconds=limits,
                )
            )

        self.revisions = {name: item.revision for name, item in before.items()}
        if not before:
            return

        planner = RefreshService(session, candidates.view, PublicationService(session, candidates.catalog))
        current = candidates.proposed_runs
        sources = planner.sources()
        assessments = planner.evaluate(policies, now, current=current, sources=sources)
        times = delivery_times(session, candidates.view.name, candidates.outputs, sources)
        for name in sorted(candidates.needed & policies.keys()):
            policy = policies[name]
            if not policy.enabled:
                continue
            status = assessments[name].status
            if status.decision.blockers:
                raise ValueError(f"{name}: replacement cannot refresh: {status.decision.blockers[0].reason}")
            for parent in status.decision.parents:
                if not policies[parent].enabled:
                    raise ValueError(f"{name}: enable the endpoint policy for {parent} first.")
            for table, seconds in policy.max_input_age_seconds.items():
                pin = current[name].inputs.get(table)
                delivered = times.get((table, pin["uuid"], pin["snapshot_id"])) if pin else None
                if not delivered or (now - delivered).total_seconds() > seconds:
                    raise ValueError(f"{name}: candidate exceeds the freshness limit for {table}.")
        for name, cause in changed.items():
            self.updates.append((assessments[name].status, before.get(name), cause))
