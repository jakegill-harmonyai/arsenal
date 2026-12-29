"""Resolve published bindings and managed selections against the same ledger evidence."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ontology.iceberg import raw_tables, tables
from ontology.model import PUBLISHED, Binding, PipelineDefinition, Snapshot
from src.lib.db.session import DbSession
from src.lib.installation import Installation, InstallationDep
from src.models.ontology.model import OntologyBinding, OntologyRefreshPolicy, OntologyRun
from src.models.ontology.registry import OntologyRunKind as Kind
from src.models.ontology.registry import OntologyRunStatus as Status
from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.refresh import BindingSelection, RefreshBlocker, RefreshDecision, RefreshPolicyRead, RefreshPolicyStatus, RefreshPreview
from src.services.ontology.ingestion.inventory import installed, sync_inventory
from src.services.ontology.publication.pins import previous_results
from src.services.ontology.publication.service import PublicationService, PublicationServiceDep
from src.services.ontology.run.queue import chosen_parameters

from .planner import RunEvidence, SourceState, Target, plan_refreshes, selected_inputs


@dataclass(frozen=True)
class Assessment:
    """Keep the typed inputs and resolved runtime alongside the public explanation."""

    status: RefreshPolicyStatus
    runtime: str
    runtime_config: dict | None
    inputs: dict[str, Snapshot]


def _evidence(run: OntologyRun) -> RunEvidence:
    return RunEvidence(
        run.id,
        run.binding_id,
        run.runtime_config,
        {key: Snapshot.model_validate(pin) for key, pin in run.inputs.items()},
        Snapshot.model_validate(run.output) if run.output else None,
    )


def upstream_policies(session: Session, installation: Installation, selected: dict[str, int]) -> dict[str, OntologyRefreshPolicy | None]:
    """Find every pipeline the selected bindings read from, at any depth. One without a policy maps to nothing."""
    found: dict[str, OntologyRefreshPolicy | None] = {}
    pending = dict(selected)
    while pending:
        rows = session.scalars(select(OntologyBinding).where(OntologyBinding.catalog == installation.name, OntologyBinding.id.in_(pending.values())))
        parents = {parent for row in rows for parent in installation.upstream(Binding(pipeline=row.pipeline, sources=row.sources)).values()}
        parents -= selected.keys() | found.keys()
        query = select(OntologyRefreshPolicy).where(OntologyRefreshPolicy.catalog == installation.name, OntologyRefreshPolicy.pipeline.in_(parents))
        policies = {row.pipeline: row for row in session.scalars(query)}
        found |= {parent: policies.get(parent) for parent in parents}
        pending = {name: row.binding_id for name, row in policies.items()}
    return found


class RefreshService:
    def __init__(self, session: Session, installation: Installation, publications: PublicationService):
        self.session = session
        self.installation = installation
        self.publications = publications
        self.catalog = installation.name

    def preview(self, body: RefreshPreview) -> list[RefreshDecision]:
        """Only an explicit selection may supersede a published binding in this projection."""
        self.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        current = {run.binding.pipeline: run for run in self.publications.get_current_runs()}
        selected = self._select_bindings(current, body.bindings)
        sources = self.sources()
        changes = frozenset(body.changed_tables)
        if unknown := changes - sources.keys():
            raise HTTPException(422, f"Unknown source: {', '.join(sorted(unknown))}")
        return self._plan(self._targets(current, selected, self._active(set(selected))), sources, changes)

    def assess(self, policies: dict[str, RefreshPolicyRead], now: datetime) -> dict[str, RefreshPolicyStatus]:
        return {name: item.status for name, item in self.evaluate(policies, now).items()}

    def evaluate(
        self,
        policies: dict[str, RefreshPolicyRead],
        now: datetime,
        *,
        current: dict[str, OntologyRun] | None = None,
        sources: dict[str, SourceState] | None = None,
    ) -> dict[str, Assessment]:
        """Assess a policy graph independently of drafts and unrelated publications."""
        if not policies:
            return {}
        selected = self._bindings({name: policy.binding_id for name, policy in policies.items()})
        # During submission, lock_selection prevents new work. Observe active runs before their
        # publications so a concurrent completion cannot make an older parent pin look ready.
        active = self._active(set(selected))
        if current is None:
            current = {run.binding.pipeline: run for run in self.publications.get_current_runs(set(selected))}
        targets = self._targets(current, selected, active, managed=True)
        if sources is None:
            sources = self.sources({table for target in targets.values() for table in raw_tables(target.binding)})
        for name, policy in policies.items():
            target = targets[name]
            blockers = list(target.blockers)
            if not policy.enabled:
                blockers.append(RefreshBlocker(reason="paused", dependency=name))
            for table, seconds in sorted(policy.max_input_age_seconds.items()):
                source = sources.get(table)
                if source and source.checkpoint and (source.last_success is None or (now - source.last_success).total_seconds() > seconds):
                    blockers.append(RefreshBlocker(reason="expired_input", dependency=table))
            targets[name] = replace(target, blockers=tuple(blockers))

        result = {}
        for decision in self._plan(targets, sources):
            name = decision.pipeline
            inputs = selected_inputs(targets[name], targets, sources)
            status = RefreshPolicyStatus(
                **policies[name].model_dump(),
                decision=decision,
                inputs={key: SnapshotRead.to_snapshot_read(pin) for key, pin in inputs.items()},
            )
            result[name] = Assessment(status, selected[name].runtime, targets[name].runtime_config, inputs)
        return result

    @staticmethod
    def _plan(targets: dict[str, Target], sources: dict[str, SourceState], changes: frozenset[str] = frozenset()) -> list[RefreshDecision]:
        try:
            return plan_refreshes(targets, sources, changes)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    def sources(self, destinations: set[str] | None = None) -> dict[str, SourceState]:
        sources = {name: SourceState(None, RefreshBlocker(reason="static_source", dependency=name)) for name in self.installation.tables}
        for sync, latest, last_success, group in self.session.execute(sync_inventory(self.catalog, destinations, completed_only=True)):
            name = sync.destination
            blocker = None
            if not installed(self.installation, sync):
                blocker = RefreshBlocker(reason="uninstalled_source", dependency=name)
            elif latest and latest.status == Status.FAILED:
                blocker = RefreshBlocker(reason="sync_failed", dependency=name)
            checkpoint = Snapshot.model_validate(sync.checkpoint) if sync.checkpoint and (not group or group.ready) else None
            sources[name] = SourceState(checkpoint, blocker, last_success, sync.connection, sync.name, latest.id if latest else None)
        return sources

    def _select_bindings(self, current: dict[str, OntologyRun], overrides: dict[str, BindingSelection]) -> dict[str, OntologyBinding]:
        selected = {name: run.binding for name, run in current.items()}
        if not overrides:
            return selected
        candidates = self._bindings({name: item.binding_id for name, item in overrides.items()})
        for name, item in overrides.items():
            if item.expected_published_binding_id != (selected[name].id if name in selected else None):
                raise HTTPException(409, f"Published binding changed for {name}")
        return selected | candidates

    def _bindings(self, ids: dict[str, int]) -> dict[str, OntologyBinding]:
        query = select(OntologyBinding).where(OntologyBinding.catalog == self.catalog, OntologyBinding.id.in_(ids.values()))
        candidates = {row.id: row for row in self.session.scalars(query)}
        for name, binding_id in ids.items():
            if binding_id not in candidates:
                raise HTTPException(404, "Unknown binding")
            if candidates[binding_id].pipeline != name:
                raise HTTPException(422, f"Binding {binding_id} does not supply {name}")
        return {name: candidates[binding_id] for name, binding_id in ids.items()}

    def _active(self, pipelines: set[str]) -> dict[str, int]:
        query = (
            select(OntologyBinding.pipeline, func.max(OntologyRun.id))
            .select_from(OntologyRun)
            .join(OntologyRun.binding)
            .where(
                OntologyRun.catalog == self.catalog,
                OntologyBinding.pipeline.in_(pipelines),
                OntologyRun.kind == Kind.REFRESH,
                OntologyRun.status.in_([Status.QUEUED, Status.RUNNING]),
            )
            .group_by(OntologyBinding.pipeline)
        )
        return dict(self.session.execute(query).all())

    def _targets(
        self, current: dict[str, OntologyRun], selected: dict[str, OntologyBinding], active: dict[str, int], *, managed: bool = False
    ) -> dict[str, Target]:
        """Read attempts in batches so the number of queries is independent of graph size."""
        ids = [row.id for row in selected.values()]
        verified = dict(
            self.session.execute(
                select(OntologyRun.binding_id, OntologyRun.inputs)
                .distinct(OntologyRun.binding_id)
                .where(
                    OntologyRun.catalog == self.catalog,
                    OntologyRun.binding_id.in_(ids),
                    OntologyRun.kind.in_([Kind.REFRESH, Kind.VALIDATION]),
                    OntologyRun.status == Status.SUCCEEDED,
                )
                .order_by(OntologyRun.binding_id, OntologyRun.id.desc())
            ).all()
        )
        refreshes = select(OntologyRun).where(OntologyRun.catalog == self.catalog, OntologyRun.kind == Kind.REFRESH)
        stopped = {
            run.binding_id: run
            for run in self.session.scalars(
                refreshes.where(OntologyRun.binding_id.in_(ids), OntologyRun.status.in_([Status.FAILED, Status.CANCELLED]))
                .distinct(OntologyRun.binding_id)
                .order_by(OntologyRun.binding_id, OntologyRun.id.desc())
            )
        }
        bindings = {name: Binding(pipeline=name, sources=row.sources) for name, row in selected.items()}
        continued = {name.partition("@")[0] for name, binding in bindings.items() if binding.previous in tables(binding)}
        history = previous_results(self.session, self.installation, continued)
        targets = {}
        for name, row in selected.items():
            blockers = []
            binding = bindings[name]
            definition = PipelineDefinition.model_validate(row.pipeline_definition)
            if self.installation.pipeline_definitions.get(name) != definition:
                if not managed:
                    raise HTTPException(409, f"Installed pipeline changed for {name}")
                blockers.append(RefreshBlocker(reason="definition_changed", dependency=name))
            if chosen := sorted(chosen_parameters(definition)):
                # Nobody is there to choose a value when a policy starts the run.
                blockers.extend(RefreshBlocker(reason="missing_parameter", dependency=item) for item in chosen)
            for table in tables(binding):
                if table.startswith(PUBLISHED) and not self.installation.producer(table):
                    blockers.append(RefreshBlocker(reason="uninstalled_source", dependency=table))
            endpoints = self.installation.upstream(binding)
            links = set(self.installation.link_input_keys(name).values())
            run = current.get(name)
            if run and run.binding_id == row.id and {key for key in run.inputs if key.startswith("link:")} != links:
                if not managed:
                    raise HTTPException(409, f"Installed link endpoints changed for {name}")
                blockers.append(RefreshBlocker(reason="definition_changed", dependency=name))
            checked = row.id in verified and {key for key in verified[row.id] if key.startswith("link:")} == links
            if managed:
                for parent in sorted(set(endpoints.values()) - selected.keys()):
                    blockers.append(RefreshBlocker(reason="missing_parent_policy", dependency=parent))
                endpoints = {key: parent for key, parent in endpoints.items() if parent in selected}
            runtime = self.installation.runtimes.installed.get(row.runtime)
            available = (
                runtime and runtime.engine in self.installation.runtimes.engines_for(definition) and self.installation.is_runtime_configured(runtime)
            )
            last = stopped.get(row.id)
            targets[name] = Target(
                binding_id=row.id,
                binding=binding,
                endpoints=endpoints,
                runtime_config=runtime.model_dump() if available else None,
                publication=_evidence(run) if run else None,
                active_run_id=active.get(name),
                stopped=_evidence(last) if last and (not run or last.id > run.id) else None,
                verified=checked,
                blockers=tuple(blockers),
                history={PUBLISHED + key: ref for key, ref in history.items() if PUBLISHED + key == binding.previous and key in continued},
            )
        return targets


def get_refresh_service(session: DbSession, installation: InstallationDep, publications: PublicationServiceDep) -> RefreshService:
    return RefreshService(session, installation, publications)


RefreshServiceDep = Annotated[RefreshService, Depends(get_refresh_service)]
