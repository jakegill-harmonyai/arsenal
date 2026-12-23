"""The producer submits one immutable manifest per full export."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ontology.model import Model, Name
from src.models.ontology.registry import OntologyRunStatus
from src.schemas.ontology.ingestion import SyncRunRead

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class GroupWrite(Model):
    name: Name
    syncs: list[Name] = Field(min_length=2)
    interval_seconds: int | None = Field(default=None, ge=60, le=31536000)

    @model_validator(mode="after")
    def unique_members(self) -> Self:
        if len(set(self.syncs)) != len(self.syncs):
            raise ValueError("A sync can only appear once in a group")
        return self


class GroupRead(GroupWrite):
    ready: bool
    next_due: datetime | None


class StagedFile(BaseModel):
    sync: str
    sha256: Digest
    size: int


class MemberCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_version: int = Field(gt=0, le=2147483647, strict=True)
    complete_through: AwareDatetime


class ExtractionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    files: dict[Name, Digest] = Field(default_factory=dict)
    coverage: dict[Name, MemberCoverage] = Field(default_factory=dict)


class ExtractionRead(BaseModel):
    id: int
    group: str
    request_id: UUID
    status: OntologyRunStatus
    members: list[SyncRunRead]
    coverage: dict[str, MemberCoverage]
