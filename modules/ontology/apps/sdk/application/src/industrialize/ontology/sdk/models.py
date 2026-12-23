"""Typed product metadata, query parameters and results."""

from __future__ import annotations

from dataclasses import dataclass
from ._api import (
    DatasetRead as Dataset,
    LinkType,
    Measure,
    ObjectRead as Object,
    ObjectReferenceRead as ObjectReference,
    Page_ObjectRead_ as LinkedObjects,
    Relation,
    Relationship,
    RowsRead,
)

__all__ = [
    "Aggregate",
    "Comparison",
    "Dataset",
    "Extract",
    "LinkedObjects",
    "LinkType",
    "Measure",
    "Object",
    "ObjectReference",
    "Query",
    "Relation",
    "Relationship",
    "Rows",
    "Selection",
    "Value",
]
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict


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


class Rows(RowsRead):
    def complete(self) -> list[dict[str, Value | None]]:
        if self.truncated:
            raise ValueError("Incomplete result. Narrow the query or request an aggregate.")
        return self.rows


@dataclass(frozen=True)
class Extract:
    run_id: int
    snapshot_id: str
    table: pa.Table
