"""Source definitions and producer declarations for registered snapshots."""

from fastapi import APIRouter

from ontology.model import TableName
from src.schemas.ontology.sources import CoverageRead, CoverageWrite, SourceVersionRead, SourceWrite
from src.services.ontology.management.sources import SourceServiceDep

router = APIRouter(prefix="/sources")


@router.get("")
def list_source_definitions(service: SourceServiceDep) -> list[SourceVersionRead]:
    return service.list_versions()


@router.get("/{table}")
def get_source_definition(table: TableName, service: SourceServiceDep, version: int | None = None) -> SourceVersionRead:
    return SourceVersionRead.model_validate(service.version(table, version), from_attributes=True)


@router.put("/{table}")
def save_source_definition(table: TableName, body: SourceWrite, service: SourceServiceDep) -> SourceVersionRead:
    return service.save(table, body)


@router.get("/{table}/coverage")
def get_source_coverage(table: TableName, service: SourceServiceDep) -> CoverageRead:
    return service.current_coverage(table)


@router.put("/{table}/coverage")
def declare_source_coverage(table: TableName, body: CoverageWrite, service: SourceServiceDep) -> CoverageRead:
    """Declare a business cutoff for the exact raw snapshot before submitting a pipeline run."""
    return service.declare(table, body)
