'''Collaborative editing of one draft per pipeline version.'''

from typing import Annotated

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.lib.db.session import DbSession
from src.models.ontology.model import OntologyDraft
from src.schemas.ontology.draft import DraftRead, DraftWrite
from src.services.ontology.binding.service import BindingService, BindingServiceDep
from src.services.ontology.catalog.service import CatalogService, CatalogServiceDep


class DraftService:
    '''An FDE can save missing inputs and columns. The revision prevents a stale editor from overwriting another save.'''

    def __init__(self, db_session: Session, catalog: CatalogService, binding_service: BindingService) -> None:
        self.db_session = db_session
        self.catalog = catalog
        self.binding_service = binding_service

    # region Core - Drafts

    def query_draft(self, pipeline: str) -> DraftRead:
        '''Opening a missing draft leaves the first save to the editor.'''
        draft = self._query_draft(pipeline)
        if draft is None:
            raise HTTPException(status_code=404, detail="Draft not found")
        return DraftRead.model_validate(draft, from_attributes=True)

    def upsert_draft(self, pipeline: str, body: DraftWrite) -> DraftRead:
        '''Revision zero creates a draft and later saves require the current revision.'''
        self._refuse_draft_invalid(pipeline, body)
        sources = body.model_dump(mode="json")["sources"]
        if body.revision == 0:
            statement = insert(OntologyDraft).values(
                pipeline=pipeline,
                catalog=self.catalog.installation.name,
                revision=1,
                sources=sources,
                base_binding_id=body.base_binding_id,
            )
            draft = self.db_session.scalar(statement.on_conflict_do_nothing(constraint="uq_ontology_drafts_target").returning(OntologyDraft))
            if draft is None:
                raise HTTPException(status_code=409, detail="Draft already exists")
        else:
            draft = self._query_draft(pipeline, lock=True)
            if draft is None or draft.revision != body.revision:
                raise HTTPException(status_code=409, detail="Draft revision changed. Reload before saving.")
            draft.revision += 1
            draft.sources = sources
            draft.base_binding_id = body.base_binding_id

        self.db_session.flush()
        result = DraftRead.model_validate(draft, from_attributes=True)
        self.db_session.commit()
        return result

    # endregion

    # region Helper - Guards

    def _refuse_draft_invalid(self, pipeline: str, body: DraftWrite) -> None:
        '''Even incomplete mappings must stay within the installed sources and pipeline.'''
        definition = self.catalog.get_pipeline_definition(pipeline)
        allowed = self.catalog.get_sources()
        if body.sources.keys() - definition.inputs.keys():
            raise HTTPException(status_code=422, detail="Unknown draft input")
        for source in body.sources.values():
            if any(item.table is not None and item.table not in allowed for item in [source, *source.lookups]):
                raise HTTPException(status_code=404, detail="Source is not installed in this installation")
        if body.base_binding_id is not None:
            binding = self.binding_service.get_binding(body.base_binding_id)
            if binding.pipeline != pipeline:
                raise HTTPException(status_code=422, detail="Base binding must belong to this pipeline")

    # endregion

    # region Helper - Queries

    def _query_draft(self, pipeline: str, *, lock: bool = False) -> OntologyDraft | None:
        '''Return None before the first save and lock existing drafts for edits when requested.'''
        query = select(OntologyDraft).where(
            OntologyDraft.catalog == self.catalog.installation.name, OntologyDraft.pipeline == pipeline
        )
        return self.db_session.scalar(query.with_for_update() if lock else query)

    # endregion


def get_draft_service(db_session: DbSession, catalog: CatalogServiceDep, binding_service: BindingServiceDep) -> DraftService:
    return DraftService(db_session, catalog, binding_service)


DraftServiceDep = Annotated[DraftService, Depends(get_draft_service), Inject(get_draft_service)]
