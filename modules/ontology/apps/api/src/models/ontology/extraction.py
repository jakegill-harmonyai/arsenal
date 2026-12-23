"""An extraction shares one claim across a fixed set of ordinary sync runs."""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base


class ExtractionGroup(Base):
    __tablename__ = "ontology_extraction_groups"
    __table_args__ = (
        UniqueConstraint("catalog", "name"),
        CheckConstraint(
            "(interval_seconds IS NULL AND next_due IS NULL) OR (interval_seconds IS NOT NULL AND interval_seconds >= 60 AND next_due IS NOT NULL)",
            name="group_schedule",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    name: Mapped[str]
    interval_seconds: Mapped[int | None]
    next_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready: Mapped[bool] = mapped_column(default=False)


class GroupMember(Base):
    __tablename__ = "ontology_extraction_members"

    sync_id: Mapped[int] = mapped_column(ForeignKey("ontology_syncs.id"), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("ontology_extraction_groups.id"), index=True)


class Extraction(Base):
    """The first member's run supplies the request ID, state and queue position."""

    __tablename__ = "ontology_extractions"

    id: Mapped[int] = mapped_column(ForeignKey("ontology_sync_runs.id"), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("ontology_extraction_groups.id"), index=True)


class ExtractionPart(Base):
    __tablename__ = "ontology_extraction_parts"
    __table_args__ = (
        UniqueConstraint("table_uuid", "snapshot_id"),
        CheckConstraint("(table_uuid IS NULL) = (snapshot_id IS NULL)", name="extraction_snapshot"),
    )

    # Only fully committed exports have a reverse lookup from a pipeline's immutable input pin.
    table_uuid: Mapped[str | None]
    snapshot_id: Mapped[int | None] = mapped_column(BigInteger)

    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_sync_runs.id"), primary_key=True)
    extraction_id: Mapped[int] = mapped_column(ForeignKey("ontology_extractions.id"), index=True)
