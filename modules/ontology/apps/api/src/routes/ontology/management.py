"""Spoke-local ontology discovery, review and change control."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from src.lib.db.pagination import Page
from src.routes.ontology import pipeline, registration, sources
from src.schemas.ontology.management import (
    Activation,
    CandidateWrite,
    ChangeVersion,
    Evidence,
    ModelRead,
    ObjectComparison,
    ObjectComparisonRequest,
    Proposal,
    ProposalRead,
    ReplaceProposal,
    Review,
    RevisionRead,
)
from src.schemas.ontology.readiness import ReadinessReport
from src.services.ontology.management.service import ManagementServiceDep
from src.services.ontology.readiness.service import ReadinessServiceDep

# AUTH Restrict ontology changes to authorized engineers and derive author identity from the caller.
router = APIRouter(prefix="/management", tags=["ontology-management"])
router.include_router(pipeline.router)
router.include_router(registration.router)
router.include_router(sources.router)
Limit = Annotated[int, Query(ge=1, le=200)]


@router.get("/readiness")
def get_ontology_readiness(service: ReadinessServiceDep) -> ReadinessReport:
    """Trace published source ages, refresh failures and affected application capabilities in this installation."""
    return service.report()


@router.get("/model")
def get_ontology_model(service: ManagementServiceDep) -> ModelRead:
    return service.model()


@router.get("/revisions")
def get_ontology_revisions(service: ManagementServiceDep, limit: Limit = 50, cursor: str | None = None) -> Page[RevisionRead]:
    return service.revisions(limit, cursor)


@router.get("/revisions/{revision_id}")
def get_ontology_revision(revision_id: int, service: ManagementServiceDep) -> ModelRead:
    return service.model(revision_id)


@router.get("/changes")
def get_ontology_changes(
    service: ManagementServiceDep, state: Literal["draft", "activated", "discarded"] | None = None, limit: Limit = 50, cursor: str | None = None
) -> Page[ProposalRead]:
    return service.changes(state, limit, cursor)


@router.post("/changes", status_code=201)
def propose_ontology_change(body: Proposal, service: ManagementServiceDep) -> ProposalRead:
    return service.propose(body)


@router.get("/changes/{change_id}")
def get_ontology_change(change_id: int, service: ManagementServiceDep) -> ProposalRead:
    return service.change(change_id)


@router.put("/changes/{change_id}")
def replace_ontology_change(change_id: int, body: ReplaceProposal, service: ManagementServiceDep) -> ProposalRead:
    return service.replace(change_id, body)


@router.post("/changes/{change_id}/runs", status_code=202)
def queue_candidates(change_id: int, body: CandidateWrite, service: ManagementServiceDep) -> dict[str, int]:
    return service.queue(change_id, body)


@router.post("/changes/{change_id}/compare")
def compare_ontology_change(change_id: int, body: ObjectComparisonRequest, service: ManagementServiceDep) -> ObjectComparison:
    """Compare a live object type with its proposed publication without activating or approving the change."""
    return service.compare(change_id, body)


@router.post("/changes/{change_id}/validate")
def validate_ontology_change(change_id: int, service: ManagementServiceDep, body: Evidence | None = None) -> Review:
    return service.validate(change_id, body)


@router.post("/changes/{change_id}/activate")
def activate_ontology_change(change_id: int, body: Activation, service: ManagementServiceDep) -> RevisionRead:
    return service.activate(change_id, body)


@router.post("/changes/{change_id}/discard")
def discard_ontology_change(change_id: int, body: ChangeVersion, service: ManagementServiceDep) -> ProposalRead:
    return service.discard(change_id, body.version)
