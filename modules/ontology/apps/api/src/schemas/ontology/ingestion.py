"""The public ingestion contract includes names and capabilities. Credentials stay local."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ontology.connectors import FileFormat, FileResource, Since
from ontology.model import ColumnName, Model, Name, Snapshot
from src.models.ontology.batches import ChangeBatch
from src.models.ontology.extraction import ExtractionGroup
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.registry import OntologyRunStatus
from src.schemas.ontology.catalog import SnapshotRead


class ConnectorRead(BaseModel):
    name: str
    version: int = 1
    delivery: Literal["pull", "upload"]
    formats: list[FileFormat] = Field(default_factory=list)


class ConnectionRead(BaseModel):
    name: str
    connector: str
    resources: list[str]


class ResourceRead(BaseModel):
    name: str
    format: FileFormat | None = None
    sheet: str | None = None
    fields: dict[str, str] | None = None


class SyncWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    connection: Name
    resource: Name
    destination: Annotated[str, Field(pattern=r"^raw\.[a-z][a-z0-9_]{0,62}$")]
    interval_seconds: int | None = Field(default=None, ge=60, le=31536000, strict=True)
    # Append reads only the rows above the highest cursor it already holds. It never sees an earlier row change or disappear.
    mode: Literal["replace", "append"] = "replace"
    cursor: ColumnName | None = None
    since: Since | None = None

    @model_validator(mode="after")
    def check_cursor(self) -> Self:
        if (self.mode == "append") != (self.cursor is not None):
            raise ValueError("Only an append sync has a cursor, and it requires one")
        return self


class SyncRunWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    source_version: int | None = Field(default=None, gt=0, le=2147483647, strict=True)
    complete_through: AwareDatetime | None = None
    # Read every row of an append sync again.
    reload: bool = False


class BatchSummary(BaseModel):
    extraction_id: UUID
    after: str
    through: str
    events: int
    applied: int | None


class SyncRunRead(BaseModel):
    batch: BatchSummary | None = Field(default=None, exclude_if=lambda v: v is None)
    id: int
    sync: str
    request_id: UUID
    status: OntologyRunStatus
    attempt: int
    file_sha256: str | None
    file_name: str | None
    file_size: int | None
    output: SnapshotRead | None
    row_count: int | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def from_run(cls, run: OntologySyncRun, name: str, batch: ChangeBatch | None = None) -> "SyncRunRead":
        return cls(
            batch=BatchSummary(
                extraction_id=batch.extraction_id,
                after=str(batch.after_position),
                through=str(batch.through_position),
                events=batch.event_count,
                applied=batch.applied_count,
            )
            if batch
            else None,
            id=run.id,
            sync=name,
            request_id=run.request_id,
            status=run.status,
            attempt=run.attempt,
            file_sha256=run.digest,
            file_name=run.file_name,
            file_size=run.file_size,
            output=SnapshotRead.to_snapshot_read(Snapshot.model_validate(run.output)) if run.output else None,
            row_count=run.row_count,
            error=run.error,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )


class SyncRead(SyncWrite):
    mode: Literal["replace", "append", "incremental"] = "replace"
    extraction_group: str | None = Field(default=None, exclude_if=lambda v: v is None)
    connector: str
    next_due: datetime | None
    checkpoint: SnapshotRead | None
    installed: bool
    format: FileFormat | None
    sheet: str | None
    latest_run: SyncRunRead | None
    last_success_at: datetime | None = None

    @classmethod
    def from_sync(
        cls,
        sync: OntologySync,
        run: OntologySyncRun | None = None,
        installed: bool = True,
        last_success_at: datetime | None = None,
        group: ExtractionGroup | None = None,
        batch: ChangeBatch | None = None,
    ) -> "SyncRead":
        resource = sync.definition["resources"][sync.resource]
        return cls(
            installed=installed,
            extraction_group=group.name if group else None,
            last_success_at=last_success_at,
            format=resource["format"] if isinstance(resource, dict) else None,
            sheet=resource.get("sheet") if isinstance(resource, dict) else None,
            mode="incremental" if batch else "append" if sync.cursor else "replace",
            cursor=sync.cursor,
            since=sync.since,
            latest_run=SyncRunRead.from_run(run, sync.name, batch) if run else None,
            name=sync.name,
            connection=sync.connection,
            resource=sync.resource,
            destination=sync.destination,
            connector=sync.definition["connector"],
            interval_seconds=sync.interval_seconds,
            next_due=sync.next_due,
            checkpoint=SnapshotRead.to_snapshot_read(Snapshot.model_validate(sync.checkpoint))
            if sync.checkpoint and (not group or group.ready)
            else None,
        )


class ConnectionWrite(BaseModel, extra="forbid"):
    """Omit profile for file uploads. SQL connections require an installed profile."""

    name: Name
    profile: Name | None = None


class ProfileRead(BaseModel):
    name: Name
    connector: str


class FileWrite(FileResource):
    name: Name
    expected_version: int = Field(default=0, ge=0)


class RelationWrite(Model):
    name: Name
    relation: str = Field(min_length=1, max_length=256)
    expected_version: int = Field(default=0, ge=0)


class ManagedResource(BaseModel):
    name: str
    version: int
    retired: bool
    format: FileFormat | None = None
    sheet: str | None = None
    relation: str | None = None


class ManagedConnection(ConnectionWrite):
    version: int
    resources: list[ManagedResource]
