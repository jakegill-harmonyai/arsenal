'''HTTP operations for mapping review, run control and published data.'''

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from src.lib.db.pagination import Page
from src.models.ontology.registry import OntologyRunStatus
from src.routes.ontology import ingestion, management
from src.routes.ontology.arrow import EXTRACT_RESPONSES, arrow_response
from src.schemas.ontology.binding import BindingPreviewRead, BindingPreviewWrite, BindingRead, BindingValidationRead, BindingWrite
from src.schemas.ontology.catalog import LinkType, ObjectType, PipelineDefinition, RuntimeRead, SourceRead
from src.schemas.ontology.contract import ContractRead, ContractWrite, PublishedResource
from src.schemas.ontology.draft import DraftRead, DraftWrite
from src.schemas.ontology.inputs import InputEvaluation
from src.schemas.ontology.publication import DatasetRead, PublicationBatch, PublicationExtract, PublicationQuery
from src.schemas.ontology.refresh import PipelineID, RefreshDecision, RefreshDecisionRead, RefreshPolicyStatus, RefreshPolicyWrite, RefreshPreview
from src.schemas.ontology.run import ObjectRead, ReplayWrite, RowsRead, RunDetailRead, RunRead, RunWrite
from src.services.ontology.binding.service import BindingServiceDep
from src.services.ontology.catalog.service import CatalogServiceDep
from src.services.ontology.contract.service import ContractServiceDep
from src.services.ontology.draft.service import DraftServiceDep
from src.services.ontology.publication.service import PublicationServiceDep
from src.services.ontology.refresh.policy import RefreshPolicyServiceDep
from src.services.ontology.refresh.service import RefreshServiceDep
from src.services.ontology.run.service import RunServiceDep


def reject_obsolete_scope(request: Request) -> None:
    '''Prevent legacy list filters from silently returning a different data set.'''
    if "customer" in request.query_params:
        raise HTTPException(422, "This API is scoped to the installed ontology. Remove the customer parameter.")


#AUTH Authorize access to sources, run controls and publications.
router = APIRouter(prefix="/ontology", tags=["ontology"], dependencies=[Depends(reject_obsolete_scope)])
router.include_router(ingestion.router)
router.include_router(management.router)
Limit = Annotated[int, Query(ge=1, le=500)]


@router.get("/object-types")
def get_object_types(catalog_service: CatalogServiceDep) -> dict[str, ObjectType]:
    return catalog_service.get_object_types()


@router.get("/link-types")
def get_link_types(catalog_service: CatalogServiceDep) -> list[LinkType]:
    return catalog_service.get_link_types()


#AUTH Restrict management to the local Console. These selections do not authorize reads.
@router.get("/contract-resources")
def get_contract_resources(service: ContractServiceDep) -> list[PublishedResource]:
    return service.get_resources()


@router.get("/contracts")
def get_contracts(service: ContractServiceDep) -> list[ContractRead]:
    return service.get_contracts()


@router.post("/contracts/evaluate")
def evaluate_inputs(body: ContractWrite, service: ContractServiceDep) -> InputEvaluation:
    return service.evaluate(body)


@router.post("/contracts/validate", status_code=204)
def validate_contract(body: ContractWrite, service: ContractServiceDep) -> Response:
    service.validate(body)
    return Response(status_code=204)


@router.get("/contracts/{application_id}")
def get_contract(application_id: UUID, service: ContractServiceDep) -> ContractRead | None:
    return service.get_contract(application_id)


@router.put("/contracts/{application_id}")
def save_contract(application_id: UUID, body: ContractWrite, service: ContractServiceDep) -> ContractRead:
    return service.save(application_id, body)


@router.get("/sources", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_sources(catalog_service: CatalogServiceDep) -> list[str]:
    return catalog_service.get_sources()


@router.get("/sources/{table}", response_model_exclude_unset=True, openapi_extra={"x-mcp": {"access": "inspect"}})
def get_source(table: str, catalog_service: CatalogServiceDep, preview_limit: Annotated[int | None, Query(ge=1, le=25)] = None) -> SourceRead:
    """Include a sample of all source columns only when a preview limit is requested."""
    return catalog_service.get_source(table, preview_limit)


@router.get("/pipelines", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_pipelines(catalog_service: CatalogServiceDep) -> list[PipelineDefinition]:
    return catalog_service.get_pipelines()


@router.get("/runtimes", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_runtimes(catalog_service: CatalogServiceDep) -> list[RuntimeRead]:
    return catalog_service.get_runtimes()


@router.post("/bindings/validate", openapi_extra={"x-mcp": {"access": "check"}})
def get_binding_validation(body: BindingWrite, binding_service: BindingServiceDep) -> BindingValidationRead:
    return binding_service.get_binding_validation(body)


@router.post("/bindings/preview", openapi_extra={"x-mcp": {"access": "check"}})
def get_binding_preview(body: BindingPreviewWrite, binding_service: BindingServiceDep) -> BindingPreviewRead:
    return binding_service.query_binding_preview(body)


@router.post("/bindings", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def append_binding(body: BindingWrite, binding_service: BindingServiceDep) -> BindingRead:
    return binding_service.append_binding(body)


@router.get("/bindings", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_bindings(
    binding_service: BindingServiceDep, pipeline: str | None = None, limit: Limit = 50, cursor: str | None = None
) -> Page[BindingRead]:
    return binding_service.get_bindings(pipeline, limit, cursor)


@router.get("/bindings/{binding_id}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_binding(binding_id: int, binding_service: BindingServiceDep) -> BindingRead:
    return binding_service.get_binding(binding_id)


@router.post("/refresh-policies/preview", openapi_extra={"x-mcp": {"access": "check"}})
def preview_refresh_policy(body: RefreshPreview, service: RefreshServiceDep) -> list[RefreshDecision]:
    """Explain committed or hypothetical input changes without registering policies or submitting runs."""
    return service.preview(body)


@router.get("/refresh-policies", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_refresh_policies(service: RefreshPolicyServiceDep) -> list[RefreshPolicyStatus]:
    """Read configured selections and live readiness. Unconfigured pipelines are manual."""
    return service.get_policies()


@router.put("/refresh-policies/{pipeline}", openapi_extra={"x-mcp": {"access": "write"}})
def amend_refresh_policy(pipeline: PipelineID, body: RefreshPolicyWrite, service: RefreshPolicyServiceDep) -> RefreshPolicyStatus:
    """Select, pause or resume a binding. Workers with on-change execution enabled submit eligible refreshes."""
    return service.amend_policy(pipeline, body)


@router.get("/refresh-decisions", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_refresh_decisions(
    service: RefreshPolicyServiceDep, pipeline: PipelineID | None = None, limit: Limit = 50, cursor: str | None = None
) -> Page[RefreshDecisionRead]:
    """Read policy changes, readiness transitions and automatic submissions with their original inputs."""
    return service.get_decisions(pipeline, limit, cursor)


@router.post("/runs", status_code=202, openapi_extra={"x-mcp": {"access": "write"}})
def append_run(body: RunWrite, run_service: RunServiceDep) -> RunDetailRead:
    return run_service.append_run(body)


@router.get("/runs", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_runs(
    run_service: RunServiceDep,
    pipeline: str | None = None,
    status: OntologyRunStatus | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> Page[RunRead]:
    return run_service.get_runs(pipeline, status, limit, cursor)


@router.get("/runs/{run_id}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_run(run_id: int, run_service: RunServiceDep) -> RunDetailRead:
    return run_service.get_run(run_id)


@router.post("/runs/{run_id}/replay", status_code=202, openapi_extra={"x-mcp": {"access": "write"}})
def append_replay(run_id: int, body: ReplayWrite, run_service: RunServiceDep) -> RunDetailRead:
    return run_service.append_replay(run_id, body)


@router.post("/runs/{run_id}/cancel", openapi_extra={"x-mcp": {"access": "write"}})
def amend_run_cancelled(run_id: int, run_service: RunServiceDep) -> RunDetailRead:
    return run_service.amend_run_cancelled(run_id)


@router.get("/runs/{run_id}/rows", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_run_rows(run_id: int, publication_service: PublicationServiceDep, limit: Limit = 50) -> RowsRead:
    return publication_service.get_run_rows(run_id, limit)


@router.get("/runs/{run_id}/steps/{step}/rows", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_step_rows(run_id: int, step: str, run_service: RunServiceDep, limit: Annotated[int, Query(ge=1, le=25)] = 25) -> RowsRead:
    return run_service.get_step_rows(run_id, step, limit)


@router.get("/publications")
def get_datasets(publication_service: PublicationServiceDep) -> list[DatasetRead]:
    return publication_service.get_datasets()


@router.get("/publications/{pipeline}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_publication(pipeline: str, publication_service: PublicationServiceDep) -> RunDetailRead:
    return publication_service.get_publication(pipeline)


@router.post("/publications/{pipeline}/query")
def get_publication_rows(pipeline: str, body: PublicationQuery, publication_service: PublicationServiceDep) -> RowsRead:
    """Project or aggregate matching rows. Set run_id to repeat a read on a retained successful refresh."""
    return publication_service.get_publication_rows(pipeline, body)


@router.post("/publications/{pipeline}/batch")
def query_publication_batch(
    pipeline: str, body: PublicationBatch, publication_service: PublicationServiceDep
) -> dict[str, RowsRead]:
    """Evaluate named chart queries against one publication. Each result reports the same run ID."""
    return publication_service.query_batch(pipeline, body)


@router.post(
    "/publications/{pipeline}/extract",
    response_class=Response,
    responses=EXTRACT_RESPONSES,
)
def extract_publication(pipeline: str, body: PublicationExtract, publication_service: PublicationServiceDep) -> Response:
    """Return a complete bounded selection as Arrow IPC. Narrow oversized requests instead of consuming a partial result."""
    return arrow_response(*publication_service.extract(pipeline, body))


@router.get("/objects/{object_type}/{ref}")
def get_object(object_type: str, ref: str, publication_service: PublicationServiceDep) -> ObjectRead:
    return publication_service.get_object(object_type, ref)


@router.get("/objects/{object_type}/{ref}/relationships/{relationship}")
def get_related_object(object_type: str, ref: str, relationship: str, publication_service: PublicationServiceDep) -> ObjectRead:
    return publication_service.get_related_object(object_type, ref, relationship)


@router.get("/objects/{object_type}/{ref}/links/{role}")
def get_linked_objects(
    object_type: str, ref: str, role: str, publication_service: PublicationServiceDep, limit: Limit = 50, cursor: str | None = None
) -> Page[ObjectRead]:
    '''Follow a forward or reverse role in reference order.'''
    return publication_service.get_linked_objects(object_type, ref, role, limit, cursor)


@router.get("/drafts/{pipeline}", openapi_extra={"x-mcp": {"access": "inspect"}})
def get_draft(pipeline: str, draft_service: DraftServiceDep) -> DraftRead:
    return draft_service.query_draft(pipeline)


@router.put("/drafts/{pipeline}", openapi_extra={"x-mcp": {"access": "write"}})
def save_draft(pipeline: str, body: DraftWrite, draft_service: DraftServiceDep) -> DraftRead:
    return draft_service.upsert_draft(pipeline, body)
