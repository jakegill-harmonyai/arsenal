"""A committed batch advances one source position and pins two Iceberg snapshots."""

from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base


class ChangeBatch(Base):
    __tablename__ = "ontology_change_batches"
    __table_args__ = (
        Index("ix_batch_history", "sync_id", "run_id"),
        UniqueConstraint("sync_id", "output_id"),
        CheckConstraint("after_position >= 0 AND through_position > after_position", name="ordered_batch"),
        CheckConstraint("(output_id IS NULL) = (journal_id IS NULL)", name="both_batch_pins"),
    )

    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_sync_runs.id"), primary_key=True)
    sync_id: Mapped[int] = mapped_column(ForeignKey("ontology_syncs.id"))
    definition_id: Mapped[int] = mapped_column(ForeignKey("ontology_source_versions.id"))
    extraction_id: Mapped[UUID]
    after_position: Mapped[int] = mapped_column(BigInteger)
    through_position: Mapped[int] = mapped_column(BigInteger)
    base_id: Mapped[int] = mapped_column(BigInteger)
    event_count: Mapped[int]
    applied_count: Mapped[int | None]
    journal_uuid: Mapped[str | None]
    journal_id: Mapped[int | None] = mapped_column(BigInteger)
    output_id: Mapped[int | None] = mapped_column(BigInteger)


class PartialRefresh(Base):
    __tablename__ = "ontology_partial_refreshes"

    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"), primary_key=True)
    base_run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"))
    affected_keys: Mapped[int] = mapped_column(BigInteger)


class RunStep(Base):
    """Rows produced by each input and typed step of a successful run."""

    __tablename__ = "ontology_run_steps"

    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"), primary_key=True)
    node: Mapped[str] = mapped_column(primary_key=True)
    rows: Mapped[int] = mapped_column(BigInteger)
    # Saved only for a step that runs in an image. Any other step can be computed again.
    sample: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
