"""Source definitions and producer declarations for registered snapshots."""

from fastapi import APIRouter

from ontology.model import TableName
from src.schemas.ontology.sources import CoverageRead, CoverageWrite, SourceVersionRead, SourceWrite
from src.services.ontology.management.sources import SourceServiceDep

router = APIRouter(prefix="/sources")


@router.get("", openapi_extra={"x-mcp": {"access": "inspect"}})
def list_source_definitions(service: SourceServiceDep) -> list[SourceVersionRead]:
    return service.list_versions()


@router.get("/{table}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_source_definition(table: TableName, service: SourceServiceDep, version: int | None = None) -> SourceVersionRead:
    return service.read_version(table, version)


@router.put("/{table}", openapi_extra={"x-mcp": {"access": "write"}})
def save_source_definition(table: TableName, body: SourceWrite, service: SourceServiceDep) -> SourceVersionRead:
    return service.save(table, body)


@router.get("/{table}/coverage", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_source_coverage(table: TableName, service: SourceServiceDep) -> CoverageRead:
    return service.current_coverage(table)


@router.put("/{table}/coverage", openapi_extra={"x-mcp": {"access": "write"}})
def declare_source_coverage(table: TableName, body: CoverageWrite, service: SourceServiceDep) -> CoverageRead:
    """Declare a business cutoff for the exact raw snapshot before submitting a pipeline run."""
    return service.declare(table, body)
