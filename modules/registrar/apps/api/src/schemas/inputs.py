"""Wire types for versioned application inputs and explicit local assignments."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

VersionedName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*@[1-9][0-9]*$")]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=63)]
Cardinality = Literal["one_to_one", "many_to_one", "many_to_many"]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class InputField(InputModel):
    type: Literal["string", "int", "instant", "boolean", "decimal"]
    value_type: VersionedName | None = Field(default=None, exclude_if=lambda value: value is None)
    nullable: bool = False
    grain: Name | None = None
    unit: str | None = Field(default=None, min_length=1, max_length=256)


class ApplicationInput(InputModel):
    name: Name
    kind: Literal["dataset", "object", "link"]
    required: bool = True
    max_coverage_age_seconds: int | None = Field(
        default=None,
        gt=0,
        le=2147483647,
        exclude_if=lambda value: value is None,
        description="Maximum age of the completeness cutoff declared for each contributing source snapshot.",
    )
    max_source_age_seconds: int | None = Field(
        default=None,
        gt=0,
        le=2147483647,
        exclude_if=lambda value: value is None,
        description="Maximum delivery age of each source used by this input for the management readiness report.",
    )
    description: str | None = Field(default=None, max_length=500)
    fields: dict[Name, InputField] = Field(default_factory=dict, max_length=100)
    key: list[Name] = Field(default_factory=list, max_length=100)
    interface: VersionedName | None = None
    source: Name | None = None
    target: Name | None = None
    cardinality: Cardinality | None = None


class Capability(InputModel):
    name: Name
    version: int = Field(gt=0, le=2147483647)
    title: str = Field(min_length=1, max_length=150)
    inputs: list[ApplicationInput] = Field(min_length=1, max_length=100)


class ApplicationRequirements(InputModel):
    capabilities: list[Capability] = Field(min_length=1, max_length=100)


class InputBinding(InputModel):
    capability: Name
    version: int = Field(gt=0)
    input: Name
    resource: str = Field(min_length=1, max_length=512)
    fields: dict[Name, Name] = Field(default_factory=dict, max_length=100)


class InputStatus(InputModel):
    input: str
    alias: str
    status: Literal["bound", "missing", "optional", "incompatible"]
    issues: list[str]


class CapabilityStatus(InputModel):
    capability: str
    version: int
    ready: bool
    inputs: list[InputStatus]


class InputEvaluation(InputModel):
    requirements: ApplicationRequirements | None
    capabilities: list[CapabilityStatus]
