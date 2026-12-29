"""Inspect installed readers and operate approved full refreshes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime

from ontology.connectors import MAX_UPLOAD
from src.schemas.ontology.batches import BatchHistory, BatchRead, BatchWrite
from src.schemas.ontology.extraction import ExtractionRead, ExtractionWrite, GroupRead, GroupWrite, StagedFile
from src.schemas.ontology.ingestion import ConnectionRead, ConnectorRead, ResourceRead, SyncRead, SyncRunRead, SyncRunWrite, SyncWrite
from src.services.ontology.ingestion.batches import BatchServiceDep
from src.services.ontology.ingestion.groups import ExtractionServiceDep
from src.services.ontology.ingestion.service import IngestionServiceDep

# AUTH Restrict resource discovery, sync management, uploads and execution to authorized operators.
router = APIRouter()
FILE_BODY = {"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}}


async def _file(request: Request) -> bytearray:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/octet-stream":
        raise HTTPException(415, "Send a single file as application/octet-stream")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Upload exceeds 32 MiB")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Empty upload")
    return data


@router.get("/connectors", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_connectors(service: IngestionServiceDep) -> list[ConnectorRead]:
    return service.get_connectors()


@router.get("/connections", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_connections(service: IngestionServiceDep) -> list[ConnectionRead]:
    return service.get_connections()


@router.get("/connections/{name}/resources", response_model_exclude_none=True, openapi_extra={"x-mcp": {"access": "inspect"}})
def get_connection_resources(name: str, service: IngestionServiceDep) -> list[ResourceRead]:
    return service.get_resources(name)


@router.get("/syncs", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_syncs(service: IngestionServiceDep) -> list[SyncRead]:
    return service.get_syncs()


@router.post("/syncs", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def append_sync(body: SyncWrite, service: IngestionServiceDep) -> SyncRead:
    return service.append_sync(body)


@router.post("/syncs/{name}/runs", status_code=202, openapi_extra={"x-mcp": {"access": "write"}})
def append_sync_run(name: str, body: SyncRunWrite, service: IngestionServiceDep) -> SyncRunRead:
    return service.append_run(
        name, body.request_id, source_version=body.source_version, complete_through=body.complete_through, reload=body.reload
    )


@router.post(
    "/syncs/{name}/uploads",
    status_code=202,
    openapi_extra=FILE_BODY,
)
async def upload_sync_file(
    name: str,
    request_id: UUID,
    request: Request,
    service: IngestionServiceDep,
    filename: str | None = Query(None, max_length=255),
    source_version: int | None = Query(None, gt=0, le=2147483647),
    complete_through: AwareDatetime | None = None,
) -> SyncRunRead:
    """Upload the original bytes of one file. The installed resource determines its format."""
    data = await _file(request)
    return await run_in_threadpool(
        service.append_run, name, request_id, data, filename, source_version=source_version, complete_through=complete_through
    )


@router.post("/syncs/{name}/batches", status_code=202, openapi_extra={"x-mcp": {"access": "write"}})
def submit_batch(name: str, body: BatchWrite, service: BatchServiceDep) -> BatchRead:
    """Deliver one ordered range against a complete, previously landed baseline."""
    return service.submit(name, body)


@router.get("/syncs/{name}/batches", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_batches(name: str, service: BatchServiceDep, before: int | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 50) -> BatchHistory:
    """Read the committed cursor independently of queued and failed deliveries."""
    return service.history(name, before, limit)


@router.get("/sync-runs", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_sync_runs(
    service: IngestionServiceDep, sync: str | None = None, before: int | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 50
) -> list[SyncRunRead]:
    return service.get_runs(sync, before, limit)


@router.get("/sync-runs/{run_id}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_sync_run(run_id: int, service: IngestionServiceDep) -> SyncRunRead:
    return service.get_run(run_id)


@router.post("/extraction-groups", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def create_extraction_group(body: GroupWrite, service: ExtractionServiceDep) -> GroupRead:
    return service.create(body)


@router.get("/extraction-groups", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_extraction_groups(service: ExtractionServiceDep) -> list[GroupRead]:
    return service.groups()


@router.put("/extraction-groups/{name}/files/{sync}", openapi_extra=FILE_BODY)
async def stage_extraction_file(name: str, sync: str, request: Request, service: ExtractionServiceDep) -> StagedFile:
    """Store one original file without advancing any member checkpoint."""
    return await run_in_threadpool(service.stage, name, sync, await _file(request))


@router.post("/extraction-groups/{name}/extractions", status_code=202, openapi_extra={"x-mcp": {"access": "write"}})
def submit_extraction(name: str, body: ExtractionWrite, service: ExtractionServiceDep) -> ExtractionRead:
    return service.submit(name, body)


@router.get("/extraction-groups/{name}/extractions", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_extractions(
    name: str, service: ExtractionServiceDep, before: int | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 50
) -> list[ExtractionRead]:
    return service.history(name, before, limit)


@router.get("/extractions/{extraction_id}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_extraction(extraction_id: int, service: ExtractionServiceDep) -> ExtractionRead:
    return service.get(extraction_id)
