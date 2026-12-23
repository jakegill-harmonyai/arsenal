"""Register source aliases. Credentials stay in the installed inventory."""

from fastapi import APIRouter

from src.lib.mcp import inspect_tool, write_tool
from src.schemas.ontology.ingestion import ConnectionWrite, FileWrite, ManagedConnection, ManagedResource, ProfileRead, RelationWrite
from src.schemas.ontology.management import ChangeVersion
from src.services.ontology.ingestion.registration import RegistrationServiceDep

router = APIRouter()


@router.get("/profiles")
@inspect_tool
def list_profiles(service: RegistrationServiceDep) -> list[ProfileRead]:
    return service.list_profiles()


@router.get("/profiles/{profile}/relations")
@inspect_tool
def discover_relations(profile: str, service: RegistrationServiceDep) -> list[str]:
    return service.relations(profile)


@router.get("/connections")
@inspect_tool
def list_managed_connections(service: RegistrationServiceDep) -> list[ManagedConnection]:
    return service.connections()


@router.post("/connections", status_code=201)
@write_tool
def create_connection(body: ConnectionWrite, service: RegistrationServiceDep) -> ManagedConnection:
    return service.create(body)


@router.post("/connections/{name}/resources", status_code=201)
@write_tool
def register_resource(name: str, body: FileWrite | RelationWrite, service: RegistrationServiceDep) -> ManagedResource:
    return service.register(name, body)


@router.post("/connections/{name}/resources/{resource}/retire")
@write_tool
def retire_resource(name: str, resource: str, body: ChangeVersion, service: RegistrationServiceDep) -> ManagedResource:
    return service.retire(name, resource, body.version)
