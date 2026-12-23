"""Manage local application registrations and their Ontology Contracts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from src.lib.db.session import DbSession
from src.schemas.application import ApplicationCreate, ApplicationRead, ApplicationUpdate
from src.schemas.contract import ContractRead, ContractWrite, Preview, PreviewRequest, PublishedResource
from src.schemas.inputs import InputEvaluation
from src.services.application.service import ApplicationServiceDep
from src.services.ontology import OntologyDep

# AUTH Restrict registration and Contract management to authorized developers.
router = APIRouter(prefix="/registrar", tags=["applications"])


@router.get("/applications")
def list_applications(service: ApplicationServiceDep) -> list[ApplicationRead]:
    return service.list()


@router.post("/applications", status_code=201)
def register_application(body: ApplicationCreate, service: ApplicationServiceDep) -> ApplicationRead:
    return service.create(body)


@router.get("/applications/{application_id}")
def get_application(application_id: UUID, service: ApplicationServiceDep) -> ApplicationRead:
    return service.get(application_id)


@router.put("/applications/{application_id}")
def update_application(application_id: UUID, body: ApplicationUpdate, service: ApplicationServiceDep) -> ApplicationRead:
    return service.update(application_id, body)


def require_registration(application_id: UUID, service: ApplicationServiceDep, session: DbSession) -> UUID:
    service.get(application_id)
    session.close()
    return application_id


RegisteredId = Annotated[UUID, Depends(require_registration)]


@router.get("/applications/{application_id}/contract")
def get_contract(registered: RegisteredId, ontology: OntologyDep) -> ContractRead | None:
    return ontology.contract(registered)


@router.put("/applications/{application_id}/contract")
def save_contract(registered: RegisteredId, body: ContractWrite, ontology: OntologyDep) -> ContractRead:
    return ontology.save(registered, body)


@router.get("/contracts")
def list_contracts(service: ApplicationServiceDep, session: DbSession, ontology: OntologyDep) -> list[ContractRead]:
    registered = {row.id for row in service.list()}
    session.close()
    return [contract for contract in ontology.contracts() if contract.application_id in registered]


@router.post("/contracts/evaluate")
def evaluate_inputs(body: ContractWrite, ontology: OntologyDep) -> InputEvaluation:
    return ontology.evaluate(body)


@router.get("/resources")
def list_resources(ontology: OntologyDep) -> list[PublishedResource]:
    return ontology.resources()


@router.post("/resources/preview")
def preview_resource(body: PreviewRequest, ontology: OntologyDep) -> Preview:
    return ontology.preview(body)
