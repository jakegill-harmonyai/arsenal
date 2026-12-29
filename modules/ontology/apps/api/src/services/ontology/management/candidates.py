"""Prepare proposed publications and promote reviewed snapshots with the model transaction."""

from uuid import uuid5

from fastapi import HTTPException
from pyiceberg.exceptions import NoSuchTableError
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ontology.iceberg import resolve as retained
from ontology.model import Binding, PipelineDefinition, Snapshot
from src.lib.installation import Installation
from src.models.ontology.management import ChangeSet
from src.models.ontology.model import OntologyBinding, OntologyRefreshPolicy, OntologyRun
from src.models.ontology.population import Candidate, Promotion, RevisionPublication, Selection
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus
from src.models.ontology.values import CandidateRules
from src.schemas.ontology.management import CandidateWrite, Definition, Evidence, pipeline_of
from src.services.ontology.catalog.service import CatalogService
from src.services.ontology.management.validation import projection_rules
from src.services.ontology.publication.service import PublicationService
from src.services.ontology.run.queue import enqueue, run_parameters


def _bindings(model: Definition):
    return {
        v.pipeline: v.binding_id
        for v in [*model.object_mappings.values(), *model.link_mappings.values()]
        if not isinstance(v, str) and v.binding_id is not None
    }


def required(base: Definition, proposal: Definition, view: Installation) -> set[str]:
    """Revalidate all dependents of a changed output, even if their own schema is stable."""

    def types(model, name):
        return {k: p.value_type for k, p in model.objects[name].properties.items() if p.value_type}

    changed = set()
    for name in base.object_mappings.keys() & proposal.object_mappings.keys():
        if types(base, name) != types(proposal, name):
            changed.add(pipeline_of(proposal.object_mappings[name]))
    for section in ("object_mappings", "link_mappings"):
        previous, following = getattr(base, section), getattr(proposal, section)
        for name in previous.keys() | following.keys():
            changed_link = (
                section == "link_mappings"
                and name in previous
                and name in following
                and base.links[name].model_dump(exclude={"display_name"}) != proposal.links[name].model_dump(exclude={"display_name"})
            )
            if previous.get(name) != following.get(name) or changed_link:
                for value in (previous.get(name), following.get(name)):
                    if value:
                        changed.add(pipeline_of(value))
    pending = set(view.selected_bindings)
    while pending:
        ready = {name for name in pending if not pending.intersection(view.link_endpoints(name).values())}
        if not ready:
            raise ValueError(f"Cyclic publication dependencies: {sorted(pending)}")
        for name in ready:
            if changed.intersection(view.link_endpoints(name).values()):
                changed.add(name)
        pending -= ready
    return changed.intersection(view.selected_bindings)


class Candidates:
    def __init__(self, session: Session, change: ChangeSet, base: Definition, model: Definition, view: Installation, *, lock: bool):
        self.session, self.change, self.view = session, change, view
        self.needed = required(base, model, view)
        self.catalog = CatalogService(view)
        self.previous = _bindings(base)
        self.scope = (Candidate.change == change.id, Candidate.version == change.version)
        self.removed = self.previous.keys() - view.selected_bindings.keys()
        self.current = {r.binding.pipeline: r for r in PublicationService(session, self.catalog).get_current_runs()}
        # A candidate on a different pipeline pins its own destination, not the publication it replaces.
        prior = {
            pipeline_of(base.object_mappings[name])
            for name, mapping in model.object_mappings.items()
            if name in base.object_mappings and pipeline_of(mapping) in self.needed
        }
        self.previous_runs = {name: self.current[name].id for name in sorted(prior & self.current.keys())}
        self.retained = {}
        if restore := change.proposal.get("restore_revision"):
            query = select(RevisionPublication).where(RevisionPublication.revision == restore, RevisionPublication.pipeline.in_(self.needed))
            self.retained = {row.pipeline: row.run_id for row in session.scalars(query)}
        self.outputs = {}
        # The active revision lock excludes policy writers. The worker claims schedule rows directly.
        scope = self.needed | self.removed
        pending = list(scope)
        while pending:
            for parent in view.link_endpoints(pending.pop()).values():
                if parent not in scope:
                    scope.add(parent)
                    pending.append(parent)
        query = (
            select(OntologyRefreshPolicy)
            .where(OntologyRefreshPolicy.catalog == view.name, OntologyRefreshPolicy.pipeline.in_(scope))
            .order_by(OntologyRefreshPolicy.pipeline)
        )
        if lock:
            query = query.with_for_update()
        self.policies = {row.pipeline: row for row in session.scalars(query)}
        self.rows = {}
        for name in sorted(self.needed):
            row = session.get(OntologyBinding, view.selected_bindings[name])
            if not row or (row.catalog, row.pipeline) != (view.name, name):
                raise ValueError(f"{name}: unknown or incompatible binding_id")
            definition = view.pipeline_definitions[name]
            if PipelineDefinition.model_validate(row.pipeline_definition) != definition:
                raise ValueError(f"{name}: binding definition changed")
            self.rows[name] = row

    @property
    def proposed_runs(self) -> dict[str, OntologyRun]:
        return {name: run for name, run in self.current.items() if name not in self.removed} | self.outputs

    def _expected(self, name):
        return self.current[name].id if name in self.current else None

    def _runs(self, selection):
        if any(selection.get(name, run_id) != run_id for name, run_id in self.retained.items()):
            raise ValueError("Use the retained publications selected for this revision")
        if selection.keys() - self.needed:
            raise ValueError("Unexpected candidate selection")
        query = (
            select(Candidate, OntologyRun)
            .options(joinedload(OntologyRun.binding))
            .join(OntologyRun, OntologyRun.id == Candidate.run_id)
            .where(*self.scope)
            .order_by(Candidate.run_id.desc())
        )
        results = {}
        for evidence, run in self.session.execute(query):
            name = evidence.pipeline
            if name in self.needed and selection.get(name, run.id) == run.id:
                results.setdefault(name, (evidence, run))
        for name, run_id in self.retained.items():
            run = self.session.get(OntologyRun, run_id, options=[joinedload(OntologyRun.binding)])
            if run is None:
                raise ValueError(f"{name}: retained publication unavailable")
            results[name] = (None, run)
        return results

    def _endpoints(self, name, runs):
        result = {}
        for field, parent in self.view.link_endpoints(name).items():
            if parent in self.needed:
                if parent not in runs or runs[parent][1].status != OntologyRunStatus.SUCCEEDED:
                    return None
                endpoint = runs[parent][1]
            else:
                endpoint = self.current.get(parent)
                if not endpoint or PipelineDefinition.model_validate(endpoint.binding.pipeline_definition) != self.view.pipeline_definitions[parent]:
                    raise ValueError(f"{name}: publish {parent} first")
            result[self.view.link_input_keys(name)[field]] = Snapshot.model_validate(endpoint.output)
        return result

    def queue(self, body: CandidateWrite) -> dict[str, int]:
        previous = {v.pipeline: v.run_id for v in self.session.scalars(select(Candidate).where(*self.scope, Candidate.request_id == body.request_id))}
        if previous:
            return previous
        runs = self._runs({})
        queued = {}
        for name, row in self.rows.items():
            if name in self.retained:
                continue
            endpoints = self._endpoints(name, runs)
            if endpoints is None:
                continue
            if name in runs:
                evidence, prior = runs[name]
                if prior.status in (OntologyRunStatus.QUEUED, OntologyRunStatus.RUNNING):
                    continue
                if (
                    prior.status == OntologyRunStatus.SUCCEEDED
                    and self._expected(name) == evidence.expected_run
                    and all(prior.inputs.get(k) == v.model_dump() for k, v in endpoints.items())
                ):
                    continue
            definition = self.view.pipeline_definitions[name]
            config = self.catalog.get_runtime(row.runtime, definition)
            inputs = self.catalog.get_inputs(Binding(pipeline=name, sources=row.sources), definition)
            run_id = enqueue(
                self.session,
                catalog=self.view.name,
                ontology_revision=self.view.model_revision,
                binding_id=row.id,
                request_id=uuid5(body.request_id, f"{self.change.id}/{self.change.version}/{name}"),
                kind=OntologyRunKind.VALIDATION,
                runtime=row.runtime,
                runtime_config=config.model_dump(),
                inputs=inputs | endpoints,
                parameters=run_parameters(self.session, definition, {}),
            )
            if run_id is None:
                raise HTTPException(409, "Conflicting candidate request")
            self.session.add(
                Candidate(
                    run_id=run_id,
                    change=self.change.id,
                    version=self.change.version,
                    request_id=body.request_id,
                    pipeline=name,
                    expected_run=self._expected(name),
                    endpoint_keys=self.view.link_endpoints(name),
                )
            )
            if rules := projection_rules(self.view, name):
                self.session.flush()
                instructions = {k: r.model_dump(mode="json") for k, r in rules.items()}
                self.session.add(CandidateRules(run_id=run_id, rules=instructions))
            queued[name] = run_id
        if not queued:
            raise HTTPException(409, "No candidate is ready to queue. Check existing runs or validate the change.")
        self.session.commit()
        return queued

    def review(self, selection: Evidence | None) -> tuple[Evidence, dict]:
        if selection:
            for name, run_id in selection.previous_runs.items():
                if self.previous_runs.get(name) != run_id:
                    raise ValueError(f"{name}: the live publication changed. Compare the current snapshots again.")
        results = self._runs(selection.run_ids if selection else {})
        pins = {}
        for name, row in self.rows.items():
            if name not in results:
                raise ValueError(f"{name}: run the proposed mapping on this change version")
            evidence, run = results[name]
            if evidence is not None and (rules := projection_rules(self.view, name)):
                frozen = self.session.get(CandidateRules, run.id)
                if not frozen or frozen.rules != {k: r.model_dump(mode="json") for k, r in rules.items()}:
                    raise ValueError(f"{name}: validation rules changed. Run the candidate again.")
            if run.status != OntologyRunStatus.SUCCEEDED:
                raise ValueError(f"{name}: candidate {run.id} {run.status.value}. {run.error or ''}".strip())
            if (
                run.catalog != self.view.name
                or run.binding_id != row.id
                or (
                    evidence is not None
                    and (
                        run.kind != OntologyRunKind.VALIDATION
                        or run.ontology_revision != self.view.model_revision
                        or evidence.expected_run != self._expected(name)
                    )
                )
            ):
                raise ValueError(f"{name}: publication changed. Run the candidate again.")
            self.catalog.refuse_uninstalled_binding(Binding(pipeline=name, sources=row.sources), self.view.pipeline_definitions[name])
            config = self.catalog.get_runtime(row.runtime, self.view.pipeline_definitions[name])
            if config.model_dump() != run.runtime_config:
                raise ValueError(f"{name}: runtime changed")
            endpoints = self._endpoints(name, results)
            if endpoints is None or any(run.inputs.get(k) != v.model_dump() for k, v in endpoints.items()):
                raise ValueError(f"{name}: endpoint changed. Run the candidate again.")
            try:
                for snapshot in [run.output] if name in self.retained else [run.output, *run.inputs.values()]:
                    retained(self.view.catalog, Snapshot.model_validate(snapshot))
            except (ValueError, NoSuchTableError, FileNotFoundError) as exc:
                raise ValueError(f"{name}: candidate snapshot unavailable") from exc
            self.outputs[name] = run
            pins[name] = [run.id, run.output, self._expected(name), run.inputs]
        reviewed = Evidence(previous_runs=self.previous_runs, run_ids={name: run.id for name, run in self.outputs.items()})
        return reviewed, {"outputs": pins, "previous": self.previous_runs, "removed": {n: self._expected(n) for n in self.removed}}

    def remember(self, revision: int):
        for name in self.previous.keys() & self.current.keys():
            self.session.add(RevisionPublication(revision=revision, pipeline=name, run_id=self.current[name].id))


def promote(session: Session, catalog: str, revision: int, base: Definition, model: Definition, run_ids: dict[str, int]):
    selected = _bindings(model)
    for name in run_ids.keys() | (_bindings(base).keys() - selected.keys()):
        run_id = run_ids.get(name)
        if run_id is not None and session.get(Promotion, run_id) is None and session.get(OntologyRun, run_id).kind == OntologyRunKind.VALIDATION:
            session.add(Promotion(run_id=run_id, revision=revision))
        session.merge(Selection(catalog=catalog, pipeline=name, revision=revision, binding_id=selected.get(name), run_id=run_id))
