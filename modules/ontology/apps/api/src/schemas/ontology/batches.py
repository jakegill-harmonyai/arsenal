"""Ordered producer deliveries. Positions and revisions are separate clocks."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.ingestion import SyncRunRead

Position = Annotated[int, Field(strict=True, ge=0, le=9223372036854775807)]


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    position: Position
    revision: Position = Field(gt=0)
    op: Literal["put", "delete"]
    row: dict[str, str | int | bool | float | None] = Field(min_length=1)


class BatchWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: UUID
    extraction_id: UUID
    source_version: int = Field(strict=True, gt=0, le=2147483647)
    base_snapshot_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    after: Position
    through: Position
    events: list[Event] = Field(min_length=1, max_length=500)
    complete_through: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        self.events.sort(key=lambda event: event.position)
        positions = [event.position for event in self.events]
        if self.after >= positions[0] or self.through != positions[-1] or len(set(positions)) != len(positions):
            raise ValueError("Supply unique positions after the cursor ending at through")
        return self


class BatchRead(BaseModel):
    batch_id: UUID
    extraction_id: UUID
    source_version: int
    base_snapshot_id: str
    after: int
    through: int
    event_count: int
    applied_count: int | None
    journal: SnapshotRead | None
    run: SyncRunRead


class BatchHistory(BaseModel):
    cursor: int
    checkpoint: SnapshotRead | None
    batches: list[BatchRead]
