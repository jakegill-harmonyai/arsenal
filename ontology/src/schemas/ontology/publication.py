'''Product reads over a current or explicitly selected publication.'''

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ontology.model import Measure, Model, Name, Relation, Relationship

RunID = Annotated[int, Field(gt=0, lt=2**31)]


class DatasetRead(Model):
    '''Describe the exact published pipeline definition without source mappings or executable SQL.'''

    pipeline: str
    run_id: int
    binding_id: int
    snapshot_id: str
    finished_at: datetime
    interface: str | None
    output: Relation
    measures: dict[str, Measure]
    relationships: dict[str, Relationship]


class Comparison(Model):
    field: Name
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte"]
    value: str | bool | int


class Selection(Model):
    fields: list[Name] | None = Field(default=None, min_length=1, max_length=100)
    equals: dict[Name, str | bool | int] = Field(default_factory=dict, max_length=20)
    filters: list[Comparison] = Field(default_factory=list, max_length=20)


class Aggregate(Model):
    op: Literal["count", "count_distinct", "min", "max", "sum"]
    field: Name | None = None

    @model_validator(mode="after")
    def check_field(self):
        if (self.op == "count") != (self.field is None):
            raise ValueError("Omit field for count and supply a field for other operations")
        return self


class ChartQuery(Selection):
    limit: int = Field(default=50, ge=1, le=500)
    group_by: list[Name] = Field(default_factory=list, max_length=10)
    aggregates: dict[Name, Aggregate] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def check_grouping(self):
        if self.group_by and not self.aggregates:
            raise ValueError("group_by requires aggregates")
        if self.aggregates and self.fields:
            raise ValueError("Use group_by and aggregates together without fields")
        if self.aggregates.keys() & set(self.group_by):
            raise ValueError("Group names and aggregate names must be distinct")
        return self


class PublicationQuery(ChartQuery):
    run_id: RunID | None = None


class PublicationBatch(Model):
    run_id: RunID | None = None
    queries: dict[Name, ChartQuery] = Field(min_length=1, max_length=16)


class PublicationExtract(Selection):
    run_id: RunID | None = None
    limit: int = Field(default=100_000, ge=1, le=100_000)
