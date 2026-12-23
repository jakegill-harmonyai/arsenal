"""Inspect installed readers and operate approved full refreshes."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from ontology.connectors import MAX_UPLOAD
from src.schemas.ontology.ingestion import ConnectionRead, ConnectorRead, ResourceRead, SyncRead, SyncRunRead, SyncRunWrite, SyncWrite
from src.services.ontology.ingestion.service import IngestionServiceDep

# AUTH Restrict resource discovery, sync management, uploads and execution to authorized operators.
router = APIRouter()


@router.get("/connectors")
def get_connectors(service: IngestionServiceDep) -> list[ConnectorRead]:
    return service.get_connectors()


@router.get("/connections")
def get_connections(service: IngestionServiceDep) -> list[ConnectionRead]:
    return service.get_connections()


@router.get("/connections/{name}/resources", response_model_exclude_none=True)
def get_connection_resources(name: str, service: IngestionServiceDep) -> list[ResourceRead]:
    return service.get_resources(name)


@router.get("/syncs")
def get_syncs(service: IngestionServiceDep) -> list[SyncRead]:
    return service.get_syncs()


@router.post("/syncs", status_code=201)
def append_sync(body: SyncWrite, service: IngestionServiceDep) -> SyncRead:
    return service.append_sync(body)


@router.post("/syncs/{name}/runs", status_code=202)
def append_sync_run(name: str, body: SyncRunWrite, service: IngestionServiceDep) -> SyncRunRead:
    return service.append_run(name, body.request_id)


@router.post(
    "/syncs/{name}/uploads",
    status_code=202,
    openapi_extra={"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def upload_sync_file(
    name: str, request_id: UUID, request: Request, service: IngestionServiceDep, filename: str | None = Query(None, max_length=255)
) -> SyncRunRead:
    """Upload the original bytes of one file. The installed resource determines its format."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/octet-stream":
        raise HTTPException(415, "Send a single file as application/octet-stream")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Upload exceeds 32 MiB")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Empty upload")
    return await run_in_threadpool(service.append_run, name, request_id, data, filename)


@router.get("/sync-runs")
def get_sync_runs(
    service: IngestionServiceDep, sync: str | None = None, before: int | None = None, limit: int = Query(50, ge=1, le=500)
) -> list[SyncRunRead]:
    return service.get_runs(sync, before, limit)


@router.get("/sync-runs/{run_id}")
def get_sync_run(run_id: int, service: IngestionServiceDep) -> SyncRunRead:
    return service.get_run(run_id)
