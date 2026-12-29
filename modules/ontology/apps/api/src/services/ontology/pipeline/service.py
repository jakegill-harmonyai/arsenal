"""Review and finalize typed pipeline versions independently from business definitions."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.model import PythonPlan
from src.lib.db.session import DbSession
from src.models.ontology.management import LinkOutput, ObjectOutput
from src.models.ontology.model import OntologyBinding, OntologyRefreshPolicy, OntologyRun
from src.models.ontology.population import PipelineDraft, PipelineVersion
from src.models.ontology.values import PipelineUnits
from src.schemas.ontology.catalog import PipelineDefinition
from src.schemas.ontology.management import PipelineFinalization
from src.schemas.ontology.pipeline import PipelineCheck, PipelineDraftEdit, PipelineDraftRead, PipelineRead, PipelineSpec, StepRead
from src.services.ontology.management.resolve import digest
from src.services.ontology.management.store import active_id
from src.services.ontology.management.values import load_units

from .catalog import compile_stored, fingerprint, read_graph, save_graph, with_pipelines
from .compiler import COMPILER, analyze, compile_spec, installed_spec


def read_draft(row: PipelineDraft) -> PipelineDraftRead:
    return PipelineDraftRead.model_validate(row, from_attributes=True)


class PipelineService:
    def __init__(self, session: Session, inventory):
        self.session = session
        self.inventory = inventory
        self.catalog = inventory.name

    def drafts(self, before: int | None, limit: int):
        stmt = select(PipelineDraft).where(PipelineDraft.catalog == self.catalog).order_by(PipelineDraft.id.desc())
        if before is not None:
            stmt = stmt.where(PipelineDraft.id < before)
        return [read_draft(row) for row in self.session.scalars(stmt.limit(limit))]

    def _row(self, draft_id: int, lock=False):
        stmt = select(PipelineDraft).where(PipelineDraft.catalog == self.catalog, PipelineDraft.id == draft_id)
        row = self.session.scalar(stmt.with_for_update() if lock else stmt)
        if row is None:
            raise HTTPException(404, "Unknown pipeline draft")
        return row

    def draft(self, draft_id):
        return read_draft(self._row(draft_id))

    def _save(self, row):
        self.session.add(row)
        self.session.flush()
        result = read_draft(row)
        self.session.commit()
        return result

    def create(self, body: PipelineSpec):
        return self._save(PipelineDraft(catalog=self.catalog, version=1, state="draft", spec=body.model_dump(mode="json")))

    def edit(self, draft_id: int, version: int, edit: PipelineDraftEdit | None = None):
        row = self._row(draft_id, True)
        if row.state != "draft" or row.version != version:
            raise HTTPException(409, "Stale or closed pipeline draft")
        if edit is None:
            row.state = "discarded"
        else:
            row.spec = edit.spec.model_dump(mode="json")
            row.version += 1
        return self._save(row)

    def _check(self, row):
        if row.state != "draft":
            raise HTTPException(409, "Pipeline draft is closed")
        spec = PipelineSpec.model_validate(row.spec)
        view = with_pipelines(self.session, self.inventory)
        versions = [d.version for d in view.pipeline_definitions.values() if d.name == spec.name]
        try:
            registry = None
            if any(rel.units for rel in spec.inputs.values()):
                registry = load_units(self.session, active_id(self.session, self.catalog))
            definition, lineage = compile_spec(spec, max(versions, default=0) + 1, registry)
        except ValueError as e:
            return PipelineCheck(version=row.version, output=None, lineage={}, issues=[str(e)], review_token=None), None
        token = digest([self.catalog, row.id, row.version, row.spec, fingerprint(definition)])
        return PipelineCheck(version=row.version, output=definition.output, lineage=lineage, issues=[], review_token=token), definition

    def validate(self, draft_id):
        return self._check(self._row(draft_id))[0]

    def finalize(self, draft_id: int, body: PipelineFinalization):
        row = self._row(draft_id, True)
        if row.state == "finalized" and row.token == body.review_token and row.version == body.version:
            return read_draft(row)
        revision = active_id(self.session, self.catalog, lock=True)
        check, definition = self._check(row)
        if check.issues or row.version != body.version or check.review_token != body.review_token:
            raise HTTPException(409, check.issues or ["Pipeline catalog or draft changed. Validate again."])
        spec = PipelineSpec.model_validate(row.spec)
        version = PipelineVersion(
            catalog=self.catalog,
            name=definition.name,
            version=definition.version,
            output_step=spec.output.step,
            compiler=COMPILER,
            fingerprint=fingerprint(definition),
        )
        self.session.add(version)
        self.session.flush()
        if any(rel.units for rel in spec.inputs.values()):
            self.session.add(PipelineUnits(pipeline=version.id, revision=revision))
        save_graph(self.session, version, spec, definition.output)
        row.state, row.pipeline, row.token = "finalized", definition.identifier, body.review_token
        return self._save(row)

    def inspect(self, pipeline: str, retire=False):
        revision = active_id(self.session, self.catalog, lock=retire)
        view = with_pipelines(self.session, self.inventory)
        definition = view.pipeline_definitions.get(pipeline)
        if not definition:
            raise HTTPException(404, "Unknown pipeline")
        row = self.session.scalar(
            select(PipelineVersion).where(
                PipelineVersion.catalog == self.catalog, PipelineVersion.name == definition.name, PipelineVersion.version == definition.version
            )
        )
        bindings = list(
            self.session.scalars(select(OntologyBinding.id).where(OntologyBinding.catalog == self.catalog, OntologyBinding.pipeline == pipeline))
        )
        deps = []
        for table in (ObjectOutput, LinkOutput):
            deps.extend(self.session.scalars(select(table.name).where(table.revision == revision, table.pipeline == pipeline)))
        if self.session.get(OntologyRefreshPolicy, (self.catalog, pipeline)):
            deps.append("refresh_policy")
        if self.session.scalar(
            select(OntologyRun.id).where(OntologyRun.binding_id.in_(bindings), OntologyRun.status.in_(["running", "queued"])).limit(1)
        ):
            deps.append("active_run")
        if retire:
            if row is None or deps:
                raise HTTPException(409, deps or ["Installed pipelines are operator-managed"])
            row.retired = True
        spec = read_graph(self.session, row) if row else installed_spec(definition)
        compiled = None
        if spec:
            compiled = compile_stored(self.session, row, spec) if row else analyze(spec, definition.version)
        steps = compiled.steps if compiled else {}
        plan = definition.query if isinstance(definition.query, PythonPlan) else None
        result = PipelineRead(
            definition=PipelineDefinition.from_model(definition, view.runtimes),
            spec=spec,
            plan=plan,
            lineage=compiled.lineage if compiled else None,
            steps={
                name: StepRead(fields=step.fields, nullable=sorted(step.nullable), key=step.key, lineage=step.lineage)
                for name, step in steps.items()
            }
            | {
                step.id: StepRead(fields=step.fields, nullable=[], key=definition.output.key if step.id == plan.output else None, lineage={})
                for step in (plan.steps if plan else [])
            },
            compiler=row.compiler if row else None,
            fingerprint=row.fingerprint if row else digest(definition.model_dump()),
            retired=bool(row and row.retired),
            bindings=bindings,
            dependents=deps,
        )
        if retire:
            self.session.commit()
        return result


def get_pipeline_service(session: DbSession, request: Request):
    return PipelineService(session, request.app.state.installation)


PipelineServiceDep = Annotated[PipelineService, Depends(get_pipeline_service)]
