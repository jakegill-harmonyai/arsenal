'''Binding requests and the evidence returned by validation and preview.'''

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ontology.model import Name, Source
from src.schemas.ontology.catalog import SnapshotRead


class BindingWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str
    runtime: Name | None = None
    sources: dict[Name, Source]


class BindingRead(BindingWrite):
    model_config = ConfigDict(from_attributes=True)
    runtime: Name
    id: int
    catalog: str
    created_at: datetime


class BindingValidationRead(BaseModel):
    inputs: dict[str, SnapshotRead]
    unavailable_inputs: list[str]
    columns: dict[str, list[str]]


class BindingPreviewWrite(BindingWrite):
    input: Name
    limit: int = Field(default=10, ge=1, le=25)


class LookupRead(BaseModel):
    path: list[str | int]
    match_count: int | None
    candidates: list[dict[str, Any]]
    truncated: bool


class PreviewRowRead(BaseModel):
    source: dict[str, Any]
    mapped: dict[str, Any]
    lookups: list[LookupRead]


class BindingPreviewRead(BaseModel):
    inputs: dict[str, SnapshotRead]
    rows: list[PreviewRowRead]
    truncated: bool
