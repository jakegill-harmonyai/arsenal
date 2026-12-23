"""Read-only health of a publication and the application capabilities that depend on it."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, computed_field

from src.models.ontology.registry import OntologyRunStatus
from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.contract import Resource
from src.schemas.ontology.inputs import InputStatus
from src.schemas.ontology.refresh import RefreshDecision
from src.schemas.ontology.sources import SourceVersionRead

Freshness = Literal["current", "expired", "unknown", "unlimited"]
State = Literal["ready", "degraded", "stale", "unavailable"]


class Readiness(BaseModel):
    state: State

    @computed_field
    @property
    def usable(self) -> bool:
        """Whether the current selection satisfies its declared requirements."""
        return self.state in ("ready", "degraded")


class RefreshAttempt(BaseModel):
    run_id: int
    binding_id: int
    status: OntologyRunStatus
    created_at: datetime
    finished_at: datetime | None
    retry_at: datetime | None


class PublishedRun(BaseModel):
    run_id: int
    binding_id: int
    snapshot_id: str
    finished_at: datetime


class SourceDelivery(BaseModel):
    """Compare the delivery used by a publication to the latest committed checkpoint."""

    snapshot: SnapshotRead
    delivered_at: datetime | None
    age_seconds: float | None
    max_age_seconds: int | None
    connection: str | None
    sync: str | None
    last_completed_sync_run_id: int | None
    last_success_at: datetime | None
    checkpoint: SnapshotRead | None
    blocker: Literal["sync_failed", "missing_checkpoint", "uninstalled_source"] | None
    advanced: bool
    freshness: Freshness
    definition: SourceVersionRead | None
    table_replaced: bool
    complete_through: datetime | None
    coverage_age_seconds: float | None
    coverage_freshness: Freshness


class PipelineReadiness(Readiness):
    publication: PublishedRun | None
    latest_refresh: RefreshAttempt | None
    policy_decision: RefreshDecision | None
    sources: dict[str, SourceDelivery]
    parents: list[str]
    changed_parents: list[str]
    missing_optional_inputs: list[str]
    definition_changed: bool


class ResourceReadiness(Resource, Readiness):
    pipelines: list[str]


class InputReadiness(InputStatus, Readiness):
    required: bool
    resource: str | None
    pipelines: list[str]
    max_source_age_seconds: int | None
    max_coverage_age_seconds: int | None
    expired_coverage: list[str]
    unknown_coverage: list[str]
    expired_sources: list[str]
    unknown_sources: list[str]


class CapabilityReadiness(Readiness):
    capability: str
    version: int
    inputs: list[InputReadiness]


class ApplicationReadiness(BaseModel):
    application_id: UUID
    contract_revision: int
    resources: list[ResourceReadiness]
    capabilities: list[CapabilityReadiness]


class ReadinessReport(BaseModel):
    checked_at: datetime
    ontology_revision: int | None
    pipelines: dict[str, PipelineReadiness]
    resources: list[ResourceReadiness]
    applications: list[ApplicationReadiness]
