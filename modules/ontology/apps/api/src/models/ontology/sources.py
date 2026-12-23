"""Source conventions evolve independently of business types and pipeline bindings."""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base


class SourceVersion(Base):
    __tablename__ = "ontology_source_versions"
    __table_args__ = (
        UniqueConstraint("catalog", "table", "version"),
        CheckConstraint("version > 0", name="positive_source_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    table: Mapped[str]
    table_uuid: Mapped[str]
    version: Mapped[int]
    owner: Mapped[str]
    natural_key: Mapped[list[str]] = mapped_column(ARRAY(String))
    update_mode: Mapped[str]
    correction_policy: Mapped[str]
    timezone: Mapped[str]
    event_time: Mapped[str | None]
    modified_at: Mapped[str | None]
    valid_from: Mapped[str | None]
    valid_to: Mapped[str | None]
    max_delivery_age_seconds: Mapped[int | None]
    max_coverage_age_seconds: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())


class SourceCoverage(Base):
    """A producer's immutable assertion about one raw snapshot under one source definition."""

    __tablename__ = "ontology_source_coverage"

    definition_id: Mapped[int] = mapped_column(ForeignKey("ontology_source_versions.id"), primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    complete_through: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())


class RunSource(Base):
    """A missing declaration at submission stays missing, even if coverage arrives later."""

    __tablename__ = "ontology_run_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["definition_id", "coverage_snapshot_id"], ["ontology_source_coverage.definition_id", "ontology_source_coverage.snapshot_id"]
        ),
    )

    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"), primary_key=True)
    definition_id: Mapped[int] = mapped_column(ForeignKey("ontology_source_versions.id"), primary_key=True)
    coverage_snapshot_id: Mapped[int | None] = mapped_column(BigInteger)


class SyncCoverage(Base):
    """Proposed coverage becomes usable only with a successful raw checkpoint."""

    __tablename__ = "ontology_sync_coverage"

    sync_run_id: Mapped[int] = mapped_column(ForeignKey("ontology_sync_runs.id"), primary_key=True)
    definition_id: Mapped[int] = mapped_column(ForeignKey("ontology_source_versions.id"))
    complete_through: Mapped[datetime] = mapped_column(DateTime(timezone=True))
