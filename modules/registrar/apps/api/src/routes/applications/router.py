"""Manage local application registrations and their Ontology Contracts."""

from uuid import UUID

from fastapi import APIRouter

from src.lib.mcp import check_tool, inspect_tool, write_tool
from src.services.contract import ContractServiceDep
from src.schemas.application import ApplicationCreate, ApplicationRead, ApplicationUpdate
from src.schemas.contract import ContractRead, ContractReview, ContractWrite, Preview, PreviewRequest, PublishedResource
from src.schemas.inputs import InputEvaluation
from src.services.application.service import ApplicationServiceDep
from src.services.ontology import OntologyDep

# AUTH Restrict registration and Contract management to authorized developers.
router = APIRouter(prefix="/registrar", tags=["applications"])


@router.get("/applications")
@inspect_tool
def list_applications(service: ApplicationServiceDep) -> list[ApplicationRead]:
    return service.list()


@router.post("/applications", status_code=201)
@write_tool
def register_application(body: ApplicationCreate, service: ApplicationServiceDep) -> ApplicationRead:
    return service.create(body)


@router.get("/applications/{application_id}")
@inspect_tool
def get_application(application_id: UUID, service: ApplicationServiceDep) -> ApplicationRead:
    return service.get(application_id)


@router.put("/applications/{application_id}")
@write_tool
def update_application(application_id: UUID, body: ApplicationUpdate, service: ApplicationServiceDep) -> ApplicationRead:
    return service.update(application_id, body)


@router.get("/applications/{application_id}/contract")
@inspect_tool
def get_contract(application_id: UUID, service: ContractServiceDep) -> ContractRead | None:
    return service.get(application_id)


@router.put("/applications/{application_id}/contract")
@write_tool
def save_contract(application_id: UUID, body: ContractWrite, service: ContractServiceDep) -> ContractRead:
    """Save a reviewed replacement with its expected revision."""
    return service.save(application_id, body)


@router.post("/applications/{application_id}/contract/review")
@check_tool
def review_contract(application_id: UUID, body: ContractWrite, service: ContractServiceDep) -> ContractReview:
    """Compare the proposed Contract with the saved revision and evaluate all capabilities."""
    return service.review(application_id, body)


@router.post("/applications/{application_id}/contract/review-dataset")
@check_tool
def review_dataset(application_id: UUID, pipeline: str, service: ContractServiceDep, provided: bool = True) -> ContractReview:
    """Propose one dataset selection while retaining other assignments. Review before save_contract."""
    return service.review_dataset(application_id, pipeline, provided)


@router.get("/contracts")
@inspect_tool
def list_contracts(service: ContractServiceDep) -> list[ContractRead]:
    return service.list()


@router.post("/contracts/evaluate")
@check_tool
def evaluate_inputs(body: ContractWrite, ontology: OntologyDep) -> InputEvaluation:
    return ontology.evaluate(body)


@router.get("/resources")
@inspect_tool
def list_resources(ontology: OntologyDep) -> list[PublishedResource]:
    return ontology.resources()


@router.post("/resources/preview")
@check_tool
def preview_resource(body: PreviewRequest, ontology: OntologyDep) -> Preview:
    return ontology.preview(body)
