"""Register source aliases. Credentials stay in the installed inventory."""

from fastapi import APIRouter

from src.schemas.ontology.ingestion import ConnectionWrite, FileWrite, ManagedConnection, ManagedResource, ProfileRead, RelationWrite
from src.schemas.ontology.management import ChangeVersion
from src.services.ontology.ingestion.registration import RegistrationServiceDep

router = APIRouter()


@router.get("/profiles", openapi_extra={"x-mcp": {"access": "inspect"}})
def list_profiles(service: RegistrationServiceDep) -> list[ProfileRead]:
    return service.list_profiles()


@router.get("/profiles/{profile}/relations", openapi_extra={"x-mcp": {"access": "inspect"}})
def discover_relations(profile: str, service: RegistrationServiceDep) -> list[str]:
    return service.relations(profile)


@router.get("/connections", openapi_extra={"x-mcp": {"access": "inspect"}})
def list_managed_connections(service: RegistrationServiceDep) -> list[ManagedConnection]:
    return service.connections()


@router.post("/connections", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def create_connection(body: ConnectionWrite, service: RegistrationServiceDep) -> ManagedConnection:
    return service.create(body)


@router.post("/connections/{name}/resources", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def register_resource(name: str, body: FileWrite | RelationWrite, service: RegistrationServiceDep) -> ManagedResource:
    return service.register(name, body)


@router.post("/connections/{name}/resources/{resource}/retire", openapi_extra={"x-mcp": {"access": "write"}})
def retire_resource(name: str, resource: str, body: ChangeVersion, service: RegistrationServiceDep) -> ManagedResource:
    return service.retire(name, resource, body.version)
