"""Application data choices are independent of the bindings that produce publications."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.schemas.ontology.inputs import ApplicationRequirements, Cardinality, InputBinding, InputField


class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["dataset", "object", "link"]
    name: str = Field(min_length=1, max_length=512)


class ContractResource(Resource):
    provided: bool
    definition: str | None = None


class ContractWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    resources: list[ContractResource] = Field(max_length=5000)
    requirements: ApplicationRequirements | None = None
    bindings: list[InputBinding] = Field(default_factory=list, max_length=5000)

    @model_validator(mode="after")
    def unique_resources(self):
        if len({(r.kind, r.name) for r in self.resources}) != len(self.resources):
            raise ValueError("Choose each resource only once")
        return self


class ContractRead(ContractWrite):
    application_id: UUID
    updated_at: datetime


class PublishedResource(Resource):
    definition: str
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
