'''PostgreSQL records for editable drafts, binding revisions and run history.'''

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.lib.db.base import Base
from src.lib.db.enums import stored_as_value
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus


class OntologyContract(Base):
    """The current resource selection for one registered application in this installation."""

    __tablename__ = "ontology_contracts"

    catalog: Mapped[str] = mapped_column(primary_key=True)
    application_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int]
    resources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    requirements: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    bindings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class OntologyBinding(Base):
    '''Each binding ID fixes a field mapping and the installed pipeline definition it was checked against.'''

    __tablename__ = "ontology_bindings"
    __table_args__ = (Index("ix_ontology_bindings_target", "catalog", "pipeline", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    pipeline: Mapped[str]
    runtime: Mapped[str]
    pipeline_definition: Mapped[dict[str, Any]] = mapped_column("contract", JSONB)
    sources: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OntologyRun(Base):
    '''A successful refresh publishes its output. Replays keep the input versions and never publish.'''

    __tablename__ = "ontology_runs"
    __table_args__ = (
        UniqueConstraint("catalog", "request_id"),
        ForeignKeyConstraint(
            ["catalog", "ontology_revision"], ["ontology_revisions.catalog", "ontology_revisions.id"], name="fk_ontology_runs_revision"
        ),
        CheckConstraint("(kind = 'replay') = (replay_of IS NOT NULL)", name="run_replay"),
        Index("ix_ontology_runs_claim", "catalog", "status", "lease_until", "id"),
        Index("ix_ontology_runs_binding", "binding_id", "id"),
        CheckConstraint("(status = 'succeeded') = (output IS NOT NULL)", name="published_output"),
        CheckConstraint("(status = 'running') = (lease_until IS NOT NULL AND claim_id IS NOT NULL)", name="run_lease"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    request_id: Mapped[UUID]
    ontology_revision: Mapped[int | None]
    binding_id: Mapped[int] = mapped_column(ForeignKey("ontology_bindings.id"))
    binding: Mapped[OntologyBinding] = relationship(lazy="raise")
    kind: Mapped[OntologyRunKind] = mapped_column(stored_as_value(OntologyRunKind, "ontology_run_kind"))
    replay_of: Mapped[int | None] = mapped_column(ForeignKey("ontology_runs.id"))
    status: Mapped[OntologyRunStatus] = mapped_column(stored_as_value(OntologyRunStatus, "ontology_run_status"))
    runtime: Mapped[str]
    runtime_config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    engine_version: Mapped[str | None]
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    parameters: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None]
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[int] = mapped_column(default=0)
    claim_id: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OntologyDraft(Base):
    '''One editable draft per catalog and pipeline. Only an immutable binding ID can be submitted to a worker.'''

    __tablename__ = "ontology_drafts"
    __table_args__ = (
        UniqueConstraint("catalog", "pipeline", name="uq_ontology_drafts_target"),
        CheckConstraint("revision > 0", name="draft_revision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    pipeline: Mapped[str]
    revision: Mapped[int]
    base_binding_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_bindings.id"))
    sources: Mapped[dict[str, Any]] = mapped_column(JSONB)
    amended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class OntologySync(Base):
    """An immutable selection of one installed resource and its exclusively owned raw table."""

    __tablename__ = "ontology_syncs"
    __table_args__ = (UniqueConstraint("catalog", "name", name="uq_sync_name"), UniqueConstraint("catalog", "destination", name="uq_sync_destination"))

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    name: Mapped[str]
    connection: Mapped[str]
    resource: Mapped[str]
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    destination: Mapped[str]
    owner: Mapped[UUID]
    cursor: Mapped[str | None]
    since: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    interval_seconds: Mapped[int | None]
    next_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checkpoint: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class OntologySyncRun(Base):
    """Only a completed extraction advances the checkpoint used by mappings."""

    __tablename__ = "ontology_sync_runs"
    __table_args__ = (
        UniqueConstraint("catalog", "request_id"),
        Index("ix_sync_active", "sync_id", unique=True, postgresql_where=text("status IN ('queued','running')")),
        Index("ix_sync_queue", "catalog", "status", "lease_until", "id"),
        CheckConstraint("(status = 'succeeded') = (output IS NOT NULL)", name="sync_output"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    sync_id: Mapped[int] = mapped_column(ForeignKey("ontology_syncs.id"))
    request_id: Mapped[UUID]
    digest: Mapped[str | None]
    file_name: Mapped[str | None]
    file_size: Mapped[int | None]
    reload: Mapped[bool] = mapped_column(server_default=text("false"))
    status: Mapped[OntologyRunStatus] = mapped_column(stored_as_value(OntologyRunStatus, "ontology_sync_status"))
    attempt: Mapped[int] = mapped_column(default=0)
    claim_id: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    row_count: Mapped[int | None]
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OntologyRefreshPolicy(Base):
    """One explicit selection per versioned pipeline. Absence leaves manual submission unchanged."""

    __tablename__ = "ontology_refresh_policies"
    __table_args__ = (
        CheckConstraint("revision > 0", name="refresh_revision"),
        CheckConstraint(
            "(mode = 'on_change' AND interval_seconds IS NULL AND next_due IS NULL) OR "
            "(mode = 'interval' AND interval_seconds IS NOT NULL AND interval_seconds >= 60 AND enabled = (next_due IS NOT NULL))",
            name="refresh_schedule",
        ),
        Index("ix_refresh_due", "catalog", "next_due", postgresql_where=text("enabled")),
        Index("ix_refresh_interval", "catalog", "next_check", "pipeline", postgresql_where=text("enabled AND mode = 'interval'")),
        Index("ix_refresh_on_change", "catalog", "next_check", "pipeline", postgresql_where=text("enabled AND mode = 'on_change'")),
    )

    catalog: Mapped[str] = mapped_column(primary_key=True)
    pipeline: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int]
    binding_id: Mapped[int] = mapped_column(ForeignKey("ontology_bindings.id"))
    enabled: Mapped[bool]
    mode: Mapped[str]
    interval_seconds: Mapped[int | None]
    max_input_age_seconds: Mapped[dict[str, int]] = mapped_column(JSONB)
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_check: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    next_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OntologyRefreshDecision(Base):
    """A pending interval decision can be revisited. Final decisions retain their selection and pins."""

    __tablename__ = "ontology_refresh_decisions"
    __table_args__ = (
        Index("ix_refresh_history", "catalog", "pipeline", "id"),
        Index("uq_refresh_slot", "catalog", "pipeline", "revision", "scheduled_for", unique=True, postgresql_where=text("scheduled_for IS NOT NULL")),
        Index("uq_refresh_decision_run", "run_id", unique=True, postgresql_where=text("run_id IS NOT NULL")),
        Index(
            "uq_refresh_policy_revision", "catalog", "pipeline", "revision", unique=True,
            postgresql_where=text("cause IN ('activated', 'updated', 'paused', 'resumed')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    pipeline: Mapped[str]
    revision: Mapped[int]
    cause: Mapped[str]
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    slot_status: Mapped[str | None]
    run_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_runs.id"))
    policy: Mapped[dict[str, Any]] = mapped_column(JSONB)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
