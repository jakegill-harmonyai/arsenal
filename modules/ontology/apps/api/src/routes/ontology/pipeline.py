"""Definition authoring for typed pipeline operations."""

from typing import Annotated

from fastapi import APIRouter, Query

from src.lib.mcp import check_tool, inspect_tool, write_tool
from src.schemas.ontology.management import ChangeVersion, PipelineFinalization
from src.schemas.ontology.pipeline import PipelineCheck, PipelineDraftEdit, PipelineDraftRead, PipelineRead, PipelineSpec
from src.services.ontology.pipeline.service import PipelineServiceDep

router = APIRouter()


@router.post("/pipeline-drafts", status_code=201)
@write_tool
def create_pipeline_draft(body: PipelineSpec, service: PipelineServiceDep) -> PipelineDraftRead:
    return service.create(body)


@router.get("/pipeline-drafts")
@inspect_tool
def get_pipeline_drafts(
    service: PipelineServiceDep, before: int | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[PipelineDraftRead]:
    return service.drafts(before, limit)


@router.get("/pipeline-drafts/{draft_id}")
@inspect_tool
def get_pipeline_draft(draft_id: int, service: PipelineServiceDep) -> PipelineDraftRead:
    return service.draft(draft_id)


@router.put("/pipeline-drafts/{draft_id}")
@write_tool
def edit_pipeline_draft(draft_id: int, body: PipelineDraftEdit, service: PipelineServiceDep) -> PipelineDraftRead:
    return service.edit(draft_id, body.version, body)


@router.post("/pipeline-drafts/{draft_id}/validate")
@check_tool
def validate_pipeline_draft(draft_id: int, service: PipelineServiceDep) -> PipelineCheck:
    return service.validate(draft_id)


@router.post("/pipeline-drafts/{draft_id}/finalize")
@write_tool
def finalize_pipeline_draft(draft_id: int, body: PipelineFinalization, service: PipelineServiceDep) -> PipelineDraftRead:
    return service.finalize(draft_id, body)


@router.post("/pipeline-drafts/{draft_id}/discard")
@write_tool
def discard_pipeline_draft(draft_id: int, body: ChangeVersion, service: PipelineServiceDep) -> PipelineDraftRead:
    return service.edit(draft_id, body.version)


@router.get("/pipelines/{pipeline}")
@inspect_tool
def inspect_pipeline(pipeline: str, service: PipelineServiceDep) -> PipelineRead:
    return service.inspect(pipeline)


@router.post("/pipelines/{pipeline}/retire")
@write_tool
def retire_pipeline(pipeline: str, service: PipelineServiceDep) -> PipelineRead:
    return service.inspect(pipeline, retire=True)
