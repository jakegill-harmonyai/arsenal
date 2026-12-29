'''Review and register mappings before submitting runs.'''

import json
from typing import Annotated

from fastapi import Depends, HTTPException
from pyiceberg.exceptions import NoSuchTableError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.model import Binding, PipelineDefinition
from src.lib.db.pagination import Page, get_before_id, to_page
from src.lib.db.session import DbSession
from src.models.ontology.model import OntologyBinding
from src.schemas.ontology.binding import BindingPreviewRead, BindingPreviewWrite, BindingRead, BindingValidationRead, BindingWrite
from src.schemas.ontology.catalog import SnapshotRead
from src.services.ontology.binding.preview import BindingPreview
from src.services.ontology.catalog.service import CatalogService, CatalogServiceDep
from src.services.ontology.management.store import active_id
from src.services.ontology.pipeline.catalog import require_active


class BindingService:
    '''A binding revision preserves the pipeline definition and source selection used for its runs.'''

    def __init__(self, db_session: Session, catalog: CatalogService):
        self.db_session = db_session
        self.catalog = catalog
        self.name = catalog.installation.name

    # region Core - Bindings

    def _default_runtime(self, definition: PipelineDefinition) -> str:
        try:
            return self.catalog.installation.runtimes.selection(pipeline=definition)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    def get_binding_validation(self, body: BindingWrite) -> BindingValidationRead:
        '''Report required columns and unbound optional inputs without saving a revision.'''
        definition = self.catalog.get_pipeline_definition(body.pipeline)
        runtime = body.runtime or self._default_runtime(definition)
        self.catalog.get_runtime(runtime, definition)
        binding = Binding.model_validate(body.model_dump(exclude={"runtime"}))
        inputs, columns = self.catalog.get_input_projection(binding, definition)
        return BindingValidationRead(
            columns=columns,
            inputs={name: SnapshotRead.to_snapshot_read(ref) for name, ref in inputs.items()},
            unavailable_inputs=sorted(definition.inputs.keys() - binding.pinned(inputs).sources.keys()),
        )

    def query_binding_preview(self, body: BindingPreviewWrite) -> BindingPreviewRead:
        '''An FDE can inspect lookup matches without running the entire pipeline.'''
        definition = self.catalog.get_pipeline_definition(body.pipeline)
        source = body.sources.get(body.input)
        if source is None:
            raise HTTPException(422, "Select an input mapped in this binding")
        binding = Binding(pipeline=body.pipeline, sources=body.sources)
        inputs, columns = self.catalog.get_input_projection(binding, definition)
        if source.table not in inputs:
            raise HTTPException(409, "This pipeline has no previous result yet")
        preview = BindingPreview(self.catalog.installation.catalog, inputs, columns)
        try:
            rows, truncated = preview.query_rows(body.input, source, body.limit)
        except (ValueError, NoSuchTableError, FileNotFoundError) as error:
            raise HTTPException(409, "The selected input snapshot is unavailable") from error
        return BindingPreviewRead(inputs={name: SnapshotRead.to_snapshot_read(ref) for name, ref in inputs.items()}, rows=rows, truncated=truncated)

    def append_binding(self, body: BindingWrite) -> BindingRead:
        '''Save the exact mapping and pipeline definition that passed validation.'''
        # Resolve once. A future change to the deployment default cannot redirect a saved binding.
        definition = self.catalog.get_pipeline_definition(body.pipeline)
        if body.runtime is None:
            body = body.model_copy(update={"runtime": self._default_runtime(definition)})
        self.get_binding_validation(body)
        if body.pipeline in self.catalog.installation.managed:
            active_id(self.db_session, self.name, shared=True)
            require_active(self.db_session, self.name, definition)
        binding = OntologyBinding(catalog=self.name, pipeline_definition=definition.model_dump(), **body.model_dump())
        self.db_session.add(binding)
        self.db_session.flush()
        result = BindingRead.model_validate(binding)
        self.db_session.commit()
        return result

    def get_binding(self, binding_id: int) -> BindingRead:
        return BindingRead.model_validate(self._query_binding(binding_id))

    def get_binding_definition(self, binding_id: int) -> tuple[Binding, PipelineDefinition, str]:
        '''Runs use the pipeline definition captured when the binding was registered.'''
        row = self._query_binding(binding_id)
        return Binding(pipeline=row.pipeline, sources=row.sources), PipelineDefinition.model_validate(row.pipeline_definition), row.runtime

    def get_bindings(self, pipeline: str | None, limit: int, cursor: str | None) -> Page[BindingRead]:
        '''A binding cursor belongs to one catalog and set of filters.'''
        fingerprint = json.dumps(["bindings", self.name, pipeline])
        rows = self._query_bindings(pipeline, get_before_id(cursor, fingerprint), limit + 1)
        return to_page([BindingRead.model_validate(row) for row in rows], limit, fingerprint)

    # endregion

    # region Helper - Queries

    def _query_binding(self, binding_id: int) -> OntologyBinding:
        '''Only return revisions from the active catalog.'''
        binding = self.db_session.scalar(select(OntologyBinding).where(OntologyBinding.catalog == self.name, OntologyBinding.id == binding_id))
        if binding is None:
            raise HTTPException(404, "Unknown binding")
        return binding

    def _query_bindings(self, pipeline: str | None, before: int | None, limit: int) -> list[OntologyBinding]:
        '''Continue below the last binding ID so new revisions do not shift the page.'''
        query = select(OntologyBinding).where(OntologyBinding.catalog == self.name)
        if pipeline is not None:
            query = query.where(OntologyBinding.pipeline == pipeline)
        if before is not None:
            query = query.where(OntologyBinding.id < before)
        return list(self.db_session.scalars(query.order_by(OntologyBinding.id.desc()).limit(limit)))

    # endregion


def get_binding_service(db_session: DbSession, catalog: CatalogServiceDep) -> BindingService:
    return BindingService(db_session, catalog)


BindingServiceDep = Annotated[BindingService, Depends(get_binding_service)]
