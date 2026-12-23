'''Define trusted pipeline definitions, field mappings and runtime choices.'''

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=63)]
TableName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")]
Kind = Literal["string", "int", "instant", "boolean", "decimal"]
UnitCode = Annotated[str, Field(pattern=r"^\S+$", max_length=64)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @classmethod
    def load(cls, path: Path):
        return cls.model_validate(yaml.safe_load(path.read_text()))


class Relation(Model):
    fields: dict[Name, Kind]
    units: dict[Name, UnitCode] = Field(default_factory=dict, exclude_if=lambda value: not value)
    key: list[Name] = Field(min_length=1)
    nullable: list[Name] = []
    # A time series is sampled along this instant. Event timestamps remain ordinary instants.
    time_series: list[Name] = Field(default_factory=list, exclude_if=lambda fields: not fields)

    @model_validator(mode="after")
    def validate_fields(self):
        '''A key needs distinct, required fields declared on the relation.'''
        if any(self.fields.get(name) not in ("int", "decimal") for name in self.units):
            raise ValueError("Units require a declared numeric field")
        if len(set(self.time_series)) != len(self.time_series) or any(self.fields.get(field) != "instant" for field in self.time_series):
            raise ValueError("time_series must contain distinct instant fields")
        if set(self.key + self.nullable) - self.fields.keys():
            raise ValueError("key and nullable fields must exist")
        if len(set(self.key)) != len(self.key) or set(self.key) & set(self.nullable):
            raise ValueError("key members must be distinct and required")
        return self


class Input(Relation):
    optional: bool = False
    references: dict[Name, list[Name]] = {}


Interface = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*@[1-9][0-9]*$")]


class Relationship(Model):
    field: Name
    interface: Interface


class Measure(Model):
    grain: Name
    description: str = Field(min_length=1)
    unit: str = Field(min_length=1)


class Step(Model):
    id: Name
    input: Name


class Project(Step):
    operation: Literal["project"]
    fields: list[Name] = Field(min_length=1)
    distinct: bool = False
    # An output column copies the same name from upstream unless it names another source.
    source: dict[Name, Name] = Field(default_factory=dict, exclude_if=lambda value: not value)


class Convert(Step):
    operation: Literal["convert"]
    field: Name
    target: Kind
    trim: bool = False


class ConvertUnit(Step):
    operation: Literal["convert_unit"]
    field: Name
    target: UnitCode


class Conversion(Model):
    """Numeric coefficients resolved at compilation. No expressions or SQL."""
    scale: str = Field(pattern=r"^[0-9]{1,6}(\.[0-9]{1,9})?$")
    offset: str = Field(pattern=r"^-?[0-9]{1,6}(\.[0-9]{1,9})?$")


class Filter(Step):
    operation: Literal["filter"]
    field: Name
    comparison: Literal["eq", "ne", "gt", "gte", "lt", "lte"]
    value: str | int | bool


class Join(Step):
    """A many-to-one join against a complete key. A left join keeps rows without a match."""

    operation: Literal["join"]
    right: Name
    match: dict[Name, Name] = Field(min_length=1)
    columns: dict[Name, Name] = Field(min_length=1)
    kind: Literal["inner", "left"] = Field(default="inner", exclude_if=lambda value: value == "inner")


class GroupAggregate(Model):
    """Count present values or add integers. The result is null while a required optional input is absent."""

    op: Literal["count", "sum"]
    field: Name
    requires: list[Name] = Field(default_factory=list, exclude_if=lambda value: not value)


class Group(Step):
    operation: Literal["group"]
    by: list[Name] = Field(min_length=1)
    count: Name | None = Field(default=None, exclude_if=lambda value: value is None)
    aggregates: dict[Name, GroupAggregate] = Field(default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_measures(self):
        if self.count is None and not self.aggregates:
            raise ValueError("group requires a count or an aggregate")
        return self


Operation = Annotated[Project | Convert | ConvertUnit | Filter | Join | Group, Field(discriminator="operation")]


class QueryPlan(Model):
    """Ordered relational operations as retained by bindings and replay."""

    steps: list[Operation] = Field(min_length=1, max_length=64)
    output: Name
    conversions: dict[Name, Conversion] = Field(default_factory=dict, exclude_if=lambda value: not value)


EngineName = Literal["duckdb", "spark"]


class PipelineDefinition(Model):
    interface: Interface | None = None
    relationships: dict[Name, Relationship] = {}
    measures: dict[Name, Measure] = {}
    name: Name
    version: int = Field(gt=0)
    inputs: dict[Name, Input] = Field(min_length=1)
    query: Annotated[str, Field(min_length=1)] | QueryPlan
    output: Relation
    engines: list[EngineName] | None = Field(default=None, min_length=1, exclude_if=lambda value: value is None)

    @property
    def identifier(self) -> str:
        return f"{self.name}@{self.version}"

    @model_validator(mode="after")
    def validate_inputs(self):
        '''Object links, measures and references must agree with the declared relations.'''
        if isinstance(self.query, str) and self.engines is None:
            raise ValueError("Installed SQL must declare compatible engines")
        if self.interface and (
            self.output.key != ["ref"] or any(self.output.fields.get(name) != "string" or name in self.output.nullable for name in ("ref", "label"))
        ):
            raise ValueError("an object interface requires a string ref key and a required string label")
        for name, link in self.relationships.items():
            if not self.interface or self.output.fields.get(link.field) != "string" or link.field in self.output.nullable:
                raise ValueError(f"{name} requires a non-null reference on an object interface")
        for field, measure in self.measures.items():
            if self.output.fields.get(field) != "int" or field in self.output.key or measure.grain not in self.inputs:
                raise ValueError(f"{field} must be an integer measure with an input grain")
        if all(item.optional for item in self.inputs.values()):
            raise ValueError("at least one input is required")
        if "availability" in self.inputs:
            raise ValueError("availability is reserved")
        for name, source in self.inputs.items():
            for target, fields in source.references.items():
                parent = self.inputs.get(target)
                if not parent or parent.optional or [source.fields.get(f) for f in fields] != [parent.fields[f] for f in parent.key]:
                    raise ValueError(f"{name} must reference a compatible, required key of {target}")
        return self


class Interval(Model):
    at: Name
    start: Name
    end: Name


class Lookup(Model):
    table: TableName
    match: dict[Name, Name] = Field(min_length=1)
    columns: dict[Name, Name] = Field(min_length=1)
    effective: Interval | None = None


class Source(Model):
    table: TableName
    columns: dict[Name, Name] = Field(min_length=1)
    lookups: list[Lookup] = []


class Binding(Model):
    pipeline: str
    sources: dict[Name, Source]

    def check(self, pipeline: PipelineDefinition) -> None:
        '''Map every field exactly once and take each key directly from its source.'''
        if self.pipeline != pipeline.identifier:
            raise ValueError(f"expected {pipeline.identifier}, got {self.pipeline}")
        unknown = self.sources.keys() - pipeline.inputs.keys()
        if unknown:
            raise ValueError(f"unknown inputs {sorted(unknown)}")
        for name, spec in pipeline.inputs.items():
            if name not in self.sources:
                if spec.optional:
                    continue
                raise ValueError(f"missing required input {name}")
            source = self.sources[name]
            if set(spec.key) - source.columns.keys():
                raise ValueError(f"{name} must map its complete key directly")
            fields = list(source.columns)
            for lookup in source.lookups:
                fields.extend(lookup.columns)
            if set(fields) != spec.fields.keys() or len(fields) != len(set(fields)):
                raise ValueError(f"{name} must map each field exactly once: {sorted(spec.fields)}")


class DuckDB(Model):
    engine: Literal["duckdb"] = "duckdb"
    threads: int = Field(default=2, ge=1, le=256)


class Spark(Model):
    engine: Literal["spark"]
    catalog: Name
    endpoint_env: str = Field(default="SPARK_REMOTE", pattern=r"^[A-Z][A-Z0-9_]*$")


class Runtimes(Model):
    installed: dict[Name, Annotated[DuckDB | Spark, Field(discriminator="engine")]]
    default: Name | None = None

    @model_validator(mode="after")
    def validate_default(self):
        if self.default is not None and self.default not in self.installed:
            raise ValueError(f"Default runtime {self.default!r} is not installed")
        return self

    def selection(self, requested: str | None = None) -> str:
        """Keep existing local inventories compatible. Never guess between multiple providers."""
        if requested is not None:
            return requested
        if self.default is not None:
            return self.default
        if len(self.installed) == 1:
            return next(iter(self.installed))
        if "local" in self.installed:
            return "local"
        raise ValueError("Select a runtime or configure an installation default")

    def engines_for(self, pipeline: PipelineDefinition) -> list[EngineName]:
        """Only installed adapters can offer execution. SQL files may further restrict compatibility."""
        engines = dict.fromkeys(config.engine for config in self.installed.values())
        return [name for name in engines if pipeline.engines is None or name in pipeline.engines]

    def resolve(self, name: str, pipeline: PipelineDefinition) -> DuckDB | Spark:
        '''Only installed runtimes supported by the pipeline may execute it.'''
        config = self.installed.get(name)
        if not config or config.engine not in self.engines_for(pipeline):
            raise ValueError(f"runtime {name!r} unavailable for {pipeline.identifier}")
        return config


class Snapshot(Model):
    table: TableName
    uuid: str
    snapshot_id: int


class Run(Model):
    id: str
    pipeline: PipelineDefinition
    binding: Binding
    runtime: str
    engine: str
    engine_version: str
    catalog: str
    inputs: dict[str, Snapshot]
    output: Snapshot | None = None
    replay_of: str | None = None
    rows: dict[str, int] = Field(default_factory=dict, exclude_if=lambda value: not value)
