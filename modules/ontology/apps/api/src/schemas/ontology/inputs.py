"""Wire types for versioned application inputs and explicit local assignments."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ontology.model import Interface, Kind

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=63)]
Cardinality = Literal["one_to_one", "many_to_one", "many_to_many"]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class InputField(InputModel):
    type: Kind
    value_type: Interface | None = Field(default=None, exclude_if=lambda v: v is None)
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
    interface: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_]*@[1-9][0-9]*$")
    source: Name | None = None
    target: Name | None = None
    cardinality: Cardinality | None = None

    def check_shape(self, inputs: dict[str, "ApplicationInput"]) -> None:
        if self.kind == "link":
            if self.fields or self.key or self.interface or not self.cardinality:
                raise ValueError(f"{self.name} needs cardinality and endpoints only")
            for endpoint in (self.source, self.target):
                if endpoint not in inputs or inputs[endpoint].kind != "object":
                    raise ValueError(f"{self.name} must connect two object inputs in this capability")
            return
        if self.source or self.target or self.cardinality or not self.fields:
            raise ValueError(f"{self.name} needs fields and cannot declare link endpoints")
        if self.kind == "dataset":
            if not self.key or self.interface or len(set(self.key)) != len(self.key):
                raise ValueError(f"{self.name} needs a distinct dataset key and no object interface")
            if any(k not in self.fields or self.fields[k].nullable for k in self.key):
                raise ValueError(f"{self.name} key must use non-nullable declared fields")
        elif (
            self.key
            or not self.interface
            or any(k not in self.fields or self.fields[k].type != "string" or self.fields[k].nullable for k in ("ref", "label"))
        ):
            raise ValueError(f"{self.name} needs an object interface and required ref and label strings, with ref as its implicit key")
        for name, field in self.fields.items():
            if self.kind == "object":
                if field.grain or (field.unit and field.type not in ("int", "decimal")):
                    raise ValueError(f"{self.name}.{name} requires a numeric property for units and cannot declare measure grain")
                continue
            if field.value_type:
                raise ValueError("Value Type references belong to object properties")
            if field.grain and (not field.unit or field.type != "int"):
                raise ValueError(f"{self.name}.{name} needs both unit and grain on an integer measure")
            if field.unit and field.type not in ("int", "decimal"):
                raise ValueError(f"{self.name}.{name} requires a numeric column for units")


class Capability(InputModel):
    name: Name
    version: int = Field(gt=0, le=2147483647)
    title: str = Field(min_length=1, max_length=150)
    inputs: list[ApplicationInput] = Field(min_length=1, max_length=100)


class ApplicationRequirements(InputModel):
    capabilities: list[Capability] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_manifest(self):
        if len({c.name for c in self.capabilities}) != len(self.capabilities):
            raise ValueError("Capability names must be unique")
        for capability in self.capabilities:
            inputs = {i.name: i for i in capability.inputs}
            if len(inputs) != len(capability.inputs):
                raise ValueError(f"{capability.name} repeats an input")
            for item in capability.inputs:
                item.check_shape(inputs)
        return self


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
