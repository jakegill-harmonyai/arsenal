"""Refresh previews, policy selections and dependency decisions for a single installation."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from ontology.model import Model, TableName
from src.models.ontology.registry import OntologyRunStatus
from src.schemas.ontology.catalog import SnapshotRead

PipelineID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,62}@[1-9][0-9]*$")]
BindingID = Annotated[int, Field(gt=0, le=2**31 - 1)]


class BindingSelection(Model):
    """A replacement is relative to the publication the caller reviewed."""

    binding_id: BindingID
    expected_published_binding_id: BindingID | None


class RefreshPreview(Model):
    """An empty request compares current publications to committed inputs."""

    bindings: dict[PipelineID, BindingSelection] = Field(default_factory=dict, max_length=500)
    changed_tables: list[TableName] = Field(default_factory=list, max_length=500)


class RefreshBlocker(Model):
    reason: Literal[
        "static_source",
        "uninstalled_source",
        "missing_checkpoint",
        "sync_failed",
        "runtime_unavailable",
        "unverified_binding",
        "stopped_refresh",
        "blocked_parent",
        "paused",
        "expired_input",
        "definition_changed",
        "missing_parent_policy",
        "missing_parameter",
    ]
    dependency: str


class RefreshDecision(Model):
    pipeline: str
    binding_id: int
    published_run_id: int | None
    active_run_id: int | None
    state: Literal["current", "ready", "running", "waiting", "blocked"]
    tables: list[str]
    parents: dict[str, int | None]
    affected_by: list[str]
    changed_tables: list[str]
    changed_parents: list[str]
    binding_changed: bool
    runtime_changed: bool
    waiting_for: list[str]
    blockers: list[RefreshBlocker]


class RefreshSelection(Model):
    binding_id: BindingID
    enabled: bool
    mode: Literal["on_change", "interval"]
    interval_seconds: int | None = Field(default=None, ge=60, le=2**31 - 1)
    max_input_age_seconds: dict[TableName, Annotated[int, Field(gt=0, le=2**31 - 1)]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if (self.mode == "interval") != (self.interval_seconds is not None):
            raise ValueError("Only interval policies require interval_seconds")
        return self


class RefreshPolicyWrite(RefreshSelection):
    """Supply zero for first activation and the last observed revision for every subsequent change."""

    expected_revision: int = Field(ge=0, lt=2**31 - 1)


class RefreshPolicyRead(RefreshSelection):
    pipeline: str
    revision: int
    activated_at: datetime
    next_due: datetime | None
    updated_at: datetime


class RefreshPolicyStatus(RefreshPolicyRead):
    """Input readiness is independent of whether a time slot is due."""

    decision: RefreshDecision
    inputs: dict[str, SnapshotRead]


class RefreshDecisionRead(BaseModel):
    id: int
    cause: Literal["activated", "updated", "paused", "resumed", "on_change", "readiness", "interval"]
    scheduled_for: datetime | None
    slot_status: Literal["pending", "skipped", "submitted", "stopped", "superseded"] | None
    run_status: OntologyRunStatus | None
    retry_at: datetime | None
    run_id: int | None
    recorded_at: datetime
    policy: RefreshPolicyStatus
