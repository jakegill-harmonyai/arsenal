"""Registrar's HTTP interface to Ontology. Selections live in Ontology."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.schemas.inputs import ApplicationRequirements, Cardinality, InputBinding, InputEvaluation, InputField


class Resource(BaseModel):
    kind: Literal["dataset", "object", "link"]
    name: str = Field(min_length=1, max_length=512)


class PublishedResource(Resource):
    definition: str | None = None
    pipeline: str
    fields: list[str]
    columns: dict[str, InputField] = Field(default_factory=dict)
    key: list[str] = Field(default_factory=list)
    interface: str | None = None
    interfaces: list[str] = Field(default_factory=list)
    cardinality: Cardinality | None = None
    source: str | None = None
    target: str | None = None
    forward: str | None = None
    reverse: str | None = None


class ContractResource(Resource):
    model_config = ConfigDict(extra="forbid", strict=True)
    provided: bool
    definition: str | None = None


class ContractWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, strict=True)
    resources: list[ContractResource] = Field(max_length=5000)
    requirements: ApplicationRequirements | None = None
    bindings: list[InputBinding] = Field(default_factory=list, max_length=5000)


class ContractRead(ContractWrite):
    application_id: UUID
    updated_at: datetime


class PreviewRequest(Resource):
    ref: str | None = Field(default=None, min_length=1, max_length=512)
    reverse: bool = False


class Preview(BaseModel):
    rows: list[dict[str, Any]]
    truncated: bool
    example: str


class ContractReview(BaseModel):
    application_id: UUID
    draft: ContractWrite
    diff: str
    evaluation: InputEvaluation
