"""Source definitions and producer declarations for registered snapshots."""

from fastapi import APIRouter

from ontology.model import TableName
from src.lib.mcp import inspect_tool, write_tool
from src.schemas.ontology.sources import CoverageRead, CoverageWrite, SourceVersionRead, SourceWrite
from src.services.ontology.management.sources import SourceServiceDep

router = APIRouter(prefix="/sources")


@router.get("")
@inspect_tool
def list_source_definitions(service: SourceServiceDep) -> list[SourceVersionRead]:
    return service.list_versions()


@router.get("/{table}")
@inspect_tool
def get_source_definition(table: TableName, service: SourceServiceDep, version: int | None = None) -> SourceVersionRead:
    return service.read_version(table, version)


@router.put("/{table}")
@write_tool
def save_source_definition(table: TableName, body: SourceWrite, service: SourceServiceDep) -> SourceVersionRead:
    return service.save(table, body)


@router.get("/{table}/coverage")
@inspect_tool
def get_source_coverage(table: TableName, service: SourceServiceDep) -> CoverageRead:
    return service.current_coverage(table)


@router.put("/{table}/coverage")
@write_tool
def declare_source_coverage(table: TableName, body: CoverageWrite, service: SourceServiceDep) -> CoverageRead:
    """Declare a business cutoff for the exact raw snapshot before submitting a pipeline run."""
    return service.declare(table, body)
