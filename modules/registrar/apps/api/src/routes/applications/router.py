"""Manage local application registrations and their Ontology Contracts."""

from uuid import UUID

from fastapi import APIRouter

from src.services.contract import ContractServiceDep
from src.schemas.application import ApplicationCreate, ApplicationRead, ApplicationUpdate
from src.schemas.contract import ContractRead, ContractReview, ContractWrite, Preview, PreviewRequest, PublishedResource
from src.schemas.inputs import InputEvaluation
from src.services.application.service import ApplicationServiceDep
from src.services.ontology import OntologyDep

# AUTH Restrict registration and Contract management to authorized developers.
router = APIRouter(prefix="/registrar", tags=["applications"])


@router.get("/applications", openapi_extra={"x-mcp": {"access": "inspect"}})
def list_applications(service: ApplicationServiceDep) -> list[ApplicationRead]:
    return service.list()


@router.post("/applications", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def register_application(body: ApplicationCreate, service: ApplicationServiceDep) -> ApplicationRead:
    return service.create(body)


@router.get("/applications/{application_id}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_application(application_id: UUID, service: ApplicationServiceDep) -> ApplicationRead:
    return service.get(application_id)


@router.put("/applications/{application_id}", openapi_extra={"x-mcp": {"access": "write"}})
def update_application(application_id: UUID, body: ApplicationUpdate, service: ApplicationServiceDep) -> ApplicationRead:
    return service.update(application_id, body)


@router.get("/applications/{application_id}/contract", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_contract(application_id: UUID, service: ContractServiceDep) -> ContractRead | None:
    return service.get(application_id)


@router.put("/applications/{application_id}/contract", openapi_extra={"x-mcp": {"access": "write"}})
def save_contract(application_id: UUID, body: ContractWrite, service: ContractServiceDep) -> ContractRead:
    """Save a reviewed replacement with its expected revision."""
    return service.save(application_id, body)


@router.post("/applications/{application_id}/contract/review", openapi_extra={"x-mcp": {"access": "check"}})
def review_contract(application_id: UUID, body: ContractWrite, service: ContractServiceDep) -> ContractReview:
    """Compare the proposed Contract with the saved revision and evaluate all capabilities."""
    return service.review(application_id, body)


@router.post("/applications/{application_id}/contract/review-dataset", openapi_extra={"x-mcp": {"access": "check"}})
def review_dataset(application_id: UUID, pipeline: str, service: ContractServiceDep, provided: bool = True) -> ContractReview:
    """Propose one dataset selection while retaining other assignments. Review before save_contract."""
    return service.review_dataset(application_id, pipeline, provided)


@router.get("/contracts", openapi_extra={"x-mcp": {"access": "inspect"}})
def list_contracts(service: ContractServiceDep) -> list[ContractRead]:
    return service.list()


@router.post("/contracts/evaluate", openapi_extra={"x-mcp": {"access": "check"}})
def evaluate_inputs(body: ContractWrite, ontology: OntologyDep) -> InputEvaluation:
    return ontology.evaluate(body)


@router.get("/resources", openapi_extra={"x-mcp": {"access": "inspect"}})
def list_resources(ontology: OntologyDep) -> list[PublishedResource]:
    return ontology.resources()


@router.post("/resources/preview", openapi_extra={"x-mcp": {"access": "check"}})
def preview_resource(body: PreviewRequest, ontology: OntologyDep) -> Preview:
    return ontology.preview(body)
