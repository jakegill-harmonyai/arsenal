'''Define trusted pipeline definitions, field mappings and runtime choices.'''

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=63)]
TableName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")]
# A column keeps the name its source system gave it. Only a pipeline's own names are normalized.
ColumnName = Annotated[str, Field(pattern=r"^[^\x00-\x1f]+$", max_length=128)]
Kind = Literal["string", "int", "instant", "boolean", "decimal"]
# A source may also hold these. A timestamp has no time zone, so a pipeline must turn it into an instant before publishing it.
InputKind = Kind | Literal["timestamp", "date", "double"]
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
    fields: dict[ColumnName, InputKind]
    key: list[ColumnName] = Field(min_length=1)
    nullable: list[ColumnName] = []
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


class PythonStep(Model):
    operation: Literal["python"]
    id: Name
    inputs: list[Name] = Field(min_length=1)
    # The columns this step returns and their types, to show beside its rows.
    fields: dict[ColumnName, str] = Field(default_factory=dict)
    description: str | None = Field(default=None, exclude_if=lambda value: value is None)


class PythonPlan(Model):
    """A reviewed image and the steps it declares. The code runs only inside that image."""

    # The digest fixes the code, its packages and its Python version. A tag could move.
    image: str = Field(pattern=r"^([a-z0-9][a-z0-9._:/-]*@)?sha256:[0-9a-f]{64}$")
    project: str = Field(pattern=r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")
    steps: list[PythonStep] = Field(min_length=1, max_length=64)
    output: Name
    # Values chosen for each run and recorded with it, such as the day to plan for.
    parameters: dict[Name, Literal["date", "datetime", "int", "str"]] = Field(default_factory=dict, exclude_if=lambda value: not value)
    # Dates that take the day the run was submitted, in UTC, when nobody chooses one.
    defaults: dict[Name, Literal["today"]] = Field(default_factory=dict, exclude_if=lambda value: not value)
    # The language models its transforms may ask. The installation makes every call.
    models: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


# Core fills this parameter with the time a run was submitted.
SUBMITTED_AT = "refreshed_at"

EngineName = Literal["duckdb", "spark", "python"]


class PipelineDefinition(Model):
    interface: Interface | None = None
    relationships: dict[Name, Relationship] = {}
    measures: dict[Name, Measure] = {}
    name: Name
    version: int = Field(gt=0)
    inputs: dict[Name, Input] = Field(min_length=1)
    query: Annotated[str, Field(min_length=1)] | QueryPlan | PythonPlan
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
        if isinstance(self.query, PythonPlan):
            self._refuse_invalid_steps(self.query)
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

    def _refuse_invalid_steps(self, plan: PythonPlan) -> None:
        available = set(self.inputs)
        for step in plan.steps:
            if step.id in available or set(step.inputs) - available:
                raise ValueError(f"{step.id}: duplicate step or unknown input")
            available.add(step.id)
        if plan.output not in available - self.inputs.keys():
            raise ValueError(f"Unknown output step {plan.output}")
        if undated := sorted(name for name in plan.defaults if plan.parameters.get(name) != "date"):
            raise ValueError(f"Only a date parameter can default to today, not {undated}")
        if self.engines is not None:
            raise ValueError("A Python pipeline always runs in its own image")


class Interval(Model):
    at: ColumnName
    start: ColumnName
    end: ColumnName


class Lookup(Model):
    table: TableName
    match: dict[ColumnName, ColumnName] = Field(min_length=1)
    columns: dict[ColumnName, ColumnName] = Field(min_length=1)
    effective: Interval | None = None


# Every pipeline's current result is a table in this namespace, named after the pipeline.
PUBLISHED = "published."


class Source(Model):
    """A raw table, or the published result of another pipeline. A pipeline that names itself reads its previous result."""

    table: TableName
    columns: dict[ColumnName, ColumnName] = Field(min_length=1)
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
            own = PUBLISHED + pipeline.name
            if any(lookup.table == own for lookup in source.lookups) or (source.table == own and not spec.optional):
                raise ValueError(f"{name} must be optional. A first run has no previous result")

    @property
    def previous(self) -> str:
        """The name under which this pipeline would read its own last result."""
        return PUBLISHED + self.pipeline.partition("@")[0]

    def pinned(self, inputs: Collection[str]) -> Binding:
        """Leave out a previous result that did not exist when the run was submitted. Anything else missing is an error."""
        if self.previous in inputs:
            return self
        return self.model_copy(update={"sources": {name: item for name, item in self.sources.items() if item.table != self.previous}})


class DuckDB(Model):
    engine: Literal["duckdb"] = "duckdb"
    threads: int = Field(default=2, ge=1, le=256)


class Spark(Model):
    engine: Literal["spark"]
    catalog: Name
    endpoint_env: str = Field(default="SPARK_REMOTE", pattern=r"^[A-Z][A-Z0-9_]*$")


class Python(Model):
    """Limits for one container. The image itself belongs to each pipeline definition."""

    engine: Literal["python"]
    cpus: int = Field(default=2, ge=1, le=64)
    memory_gb: int = Field(default=1, ge=1, le=256)
    # Time spent on the pipeline's own work. Waiting for a model does not count.
    seconds: int = Field(default=120, ge=1, le=86400)


Runtime = DuckDB | Spark | Python


class Runtimes(Model):
    installed: dict[Name, Annotated[Runtime, Field(discriminator="engine")]]
    default: Name | None = None

    @model_validator(mode="after")
    def validate_default(self):
        if self.default is not None and self.default not in self.installed:
            raise ValueError(f"Default runtime {self.default!r} is not installed")
        return self

    def selection(self, requested: str | None = None, pipeline: PipelineDefinition | None = None) -> str:
        """Keep existing local inventories compatible. Never guess between multiple providers."""
        if requested is not None:
            return requested
        if pipeline and isinstance(pipeline.query, PythonPlan):
            # The default runs queries. It cannot run an image.
            names = [name for name, config in self.installed.items() if config.engine == "python"]
            if len(names) != 1:
                raise ValueError(f"Select one of the runtimes that run images: {sorted(names)}")
            return names[0]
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
        if isinstance(pipeline.query, PythonPlan):
            return [name for name in engines if name == "python"]
        return [name for name in engines if name != "python" and (pipeline.engines is None or name in pipeline.engines)]

    def resolve(self, name: str, pipeline: PipelineDefinition) -> Runtime:
        '''Only installed runtimes supported by the pipeline may execute it.'''
        config = self.installed.get(name)
        if not config or config.engine not in self.engines_for(pipeline):
            raise ValueError(f"runtime {name!r} unavailable for {pipeline.identifier}")
        return config


class Snapshot(Model):
    table: TableName
    uuid: str
    snapshot_id: int


class Sample(Model):
    """The first rows of one step, kept because only the image can compute them again."""

    fields: list[str]
    rows: list[dict[str, str | int | float | bool | None]]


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
    parameters: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    rows: dict[str, int] = Field(default_factory=dict, exclude_if=lambda value: not value)
    samples: dict[str, Sample] = Field(default_factory=dict, exclude_if=lambda value: not value)
