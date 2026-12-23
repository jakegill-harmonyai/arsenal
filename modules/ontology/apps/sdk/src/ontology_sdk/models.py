'''Typed product metadata, query parameters and results.'''

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict

from pydantic import BaseModel

if TYPE_CHECKING:
    import pyarrow as pa

Value = str | int | bool


class Comparison(TypedDict):
    field: str
    op: Literal["eq", "ne", "lt", "lte", "gt", "gte"]
    value: Value


class Aggregate(TypedDict):
    op: Literal["count", "count_distinct", "min", "max", "sum"]
    field: NotRequired[str]


class Selection(TypedDict, total=False):
    fields: list[str]
    equals: dict[str, Value]
    filters: list[Comparison]
    limit: int


class Query(Selection, total=False):
    group_by: list[str]
    aggregates: dict[str, Aggregate]


class Measure(BaseModel):
    grain: str
    unit: str
    description: str


class Relation(BaseModel):
    fields: dict[str, Literal["int", "instant", "boolean", "string"]]
    key: list[str]
    nullable: list[str]
    time_series: list[str] = []


class Relationship(BaseModel):
    field: str
    interface: str


class Dataset(BaseModel):
    pipeline: str
    binding_id: int
    run_id: int
    snapshot_id: str
    finished_at: datetime
    interface: str | None
    output: Relation
    measures: dict[str, Measure]
    relationships: dict[str, Relationship]


class ObjectReference(BaseModel):
    object_type: str
    ref: str


class Object(ObjectReference):
    interface: str
    run_id: int
    label: str
    properties: dict[str, Value | None]
    relationships: dict[str, ObjectReference]


class LinkType(BaseModel):
    name: str
    source: str
    target: str
    forward: str
    reverse: str
    pipeline: str
    source_field: str
    target_field: str
    backing: Literal["foreign_key", "join_table"]
    cardinality: Literal["one_to_one", "many_to_one", "many_to_many"]


class LinkedObjects(BaseModel):
    items: list[Object]
    next_cursor: str | None
    has_more: bool


class Rows(BaseModel):
    run_id: int
    rows: list[dict[str, Value | None]]
    truncated: bool

    def complete(self) -> list[dict[str, Value | None]]:
        if self.truncated:
            raise ValueError("Incomplete result. Narrow the query or request an aggregate.")
        return self.rows


@dataclass(frozen=True)
class Extract:
    run_id: int
    snapshot_id: str
    table: pa.Table
