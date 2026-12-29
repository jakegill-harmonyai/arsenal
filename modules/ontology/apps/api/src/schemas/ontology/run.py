'''Run requests, execution history and object references returned to clients.'''

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ontology.model import Name, Snapshot
from src.models.ontology.model import OntologyRun
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus
from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.sources import PinnedSource


class RunWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    binding_id: int = Field(gt=0)
    kind: Literal["refresh", "validation"] = "refresh"
    request_id: UUID
    parameters: dict[Name, str] = Field(default_factory=dict)
    # Ignore the pipeline's previous result and build its history again.
    restart: bool = False


class ReplayWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    runtime: Name | None = None


class RunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ontology_revision: int | None
    request_id: UUID
    binding_id: int
    kind: OntologyRunKind
    status: OntologyRunStatus
    runtime: str
    engine_version: str | None
    replay_of: int | None
    attempt: int
    retry_at: datetime | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class IncrementalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    base_run_id: int
    affected_keys: int


class BatchPin(BaseModel):
    batch_id: UUID
    extraction_id: UUID
    through: int


class RunDetailRead(RunRead):
    incremental: IncrementalRead | None = Field(default=None, exclude_if=lambda value: value is None)
    batches: dict[str, BatchPin] = Field(default_factory=dict, exclude_if=lambda values: not values)
    inputs: dict[str, SnapshotRead]
    parameters: dict[str, str] = Field(default_factory=dict, exclude_if=lambda values: not values)
    extractions: dict[str, int] = Field(default_factory=dict, exclude_if=lambda values: not values)
    source_semantics: dict[str, PinnedSource] = Field(default_factory=dict, exclude_if=lambda values: not values)
    # Older runs and runs whose figures could not be read have no counts.
    rows: dict[str, int] = Field(default_factory=dict, exclude_if=lambda values: not values)
    output: SnapshotRead | None
    engine: str
    pipeline: str

    @classmethod
    def to_run_detail_read(
        cls, run: OntologyRun, sources: dict[str, PinnedSource], extractions: dict[str, int],
        batches: dict[str, BatchPin], incremental: IncrementalRead | None, rows: dict[str, int],
    ) -> "RunDetailRead":
        '''Each result identifies the pipeline, engine and source snapshots.'''
        return cls(
            **RunRead.model_validate(run).model_dump(),
            pipeline=run.binding.pipeline,
            source_semantics=sources,
            extractions=extractions,
            batches=batches,
            incremental=incremental,
            rows=rows,
            engine=run.runtime_config["engine"],
            parameters=run.parameters,
            inputs={name: SnapshotRead.to_snapshot_read(Snapshot.model_validate(value)) for name, value in run.inputs.items()},
            output=SnapshotRead.to_snapshot_read(Snapshot.model_validate(run.output)) if run.output else None,
        )


class RowsRead(BaseModel):
    run_id: int
    rows: list[dict[str, Any]]
    truncated: bool


class ObjectReferenceRead(BaseModel):
    object_type: str
    ref: str


class ObjectRead(BaseModel):
    run_id: int
    object_type: str
    interface: str
    interfaces: list[str] = Field(default_factory=list)
    ref: str
    label: str
    properties: dict[str, Any]
    relationships: dict[str, ObjectReferenceRead]
