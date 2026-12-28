"""Public metadata and review contracts. Identifiers are local to the installed ontology."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from ontology.model import Interface, Kind, Model, Name, UnitCode
from src.schemas.ontology.values import QuantityKind, Unit, ValueType

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*$", max_length=128)]
LinkID = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*(\.[a-z][a-z0-9_]*)?$", max_length=192)]
Pipeline = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*@[1-9][0-9]*$", max_length=96)]
InterfaceID = Annotated[Interface, Field(max_length=128)]
Label = Annotated[str, Field(min_length=1, max_length=256, pattern=r"\S")]


class Property(Model):
    type: Kind | None = None
    value_type: InterfaceID | None = Field(default=None, exclude_if=lambda v: v is None)
    nullable: bool = False
    display_name: Label | None = None

    @model_validator(mode="after")
    def require_type(self) -> Self:
        if not self.type and not self.value_type:
            raise ValueError("Provide type or value_type")
        return self


class InterfaceDefinition(Model):
    properties: dict[Name, Property]
    roles: dict[Name, InterfaceID] = Field(default_factory=dict)


class ObjectDefinition(Model):
    display_name: Label | None = None
    implements: InterfaceID | list[InterfaceID] | None = Field(
        default=None, description="One interface reads back as a string and several as a list. Order has no meaning."
    )
    properties: dict[Name, Property]
    key: Name = "ref"
    title: Name = "label"

    @field_validator("implements")
    @classmethod
    def one_spelling(cls, value: str | list[str] | None) -> str | list[str] | None:
        """Clients that expect a single interface keep working until a type implements a second one."""
        if not isinstance(value, list):
            return value
        if len(value) != len(set(value)):
            raise ValueError("List each interface once")
        return value if len(value) > 1 else next(iter(value), None)

    @property
    def interfaces(self) -> list[str]:
        return [self.implements] if isinstance(self.implements, str) else self.implements or []


class LinkDefinition(Model):
    display_name: Label | None = None
    source: Identifier
    target: Identifier
    forward: Name
    reverse: Name
    cardinality: Literal["one_to_one", "many_to_one", "many_to_many"]


class ObjectMapping(Model):
    pipeline: Pipeline
    binding_id: int = Field(gt=0)
    fields: dict[Name, Name]


def pipeline_of(mapping: str | ObjectMapping) -> str:
    return mapping if isinstance(mapping, str) else mapping.pipeline


class LinkMapping(Model):
    binding_id: int | None = Field(default=None, gt=0, exclude_if=lambda v: v is None)
    pipeline: Pipeline
    backing: Literal["foreign_key", "join_table"]
    source_field: Name
    target_field: Name


class Definition(Model):
    quantity_kinds: dict[Name, QuantityKind] = Field(default_factory=dict)
    units: dict[UnitCode, Unit] = Field(default_factory=dict)
    value_types: dict[InterfaceID, ValueType] = Field(default_factory=dict)
    interfaces: dict[InterfaceID, InterfaceDefinition] = Field(default_factory=dict)
    objects: dict[Identifier, ObjectDefinition] = Field(default_factory=dict)
    links: dict[LinkID, LinkDefinition] = Field(default_factory=dict)
    object_mappings: dict[Identifier, Pipeline | ObjectMapping] = Field(default_factory=dict)
    link_mappings: dict[LinkID, LinkMapping] = Field(default_factory=dict)


class Edits(Model):
    """Upsert whole members by ID. Null removes a member. Omission preserves it."""

    quantity_kinds: dict[Name, QuantityKind | None] = Field(default_factory=dict)
    units: dict[UnitCode, Unit | None] = Field(default_factory=dict)
    value_types: dict[InterfaceID, ValueType | None] = Field(default_factory=dict)
    interfaces: dict[InterfaceID, InterfaceDefinition | None] = Field(default_factory=dict)
    objects: dict[Identifier, ObjectDefinition | None] = Field(default_factory=dict)
    links: dict[LinkID, LinkDefinition | None] = Field(default_factory=dict)
    object_mappings: dict[Identifier, Pipeline | ObjectMapping | None] = Field(default_factory=dict)
    link_mappings: dict[LinkID, LinkMapping | None] = Field(default_factory=dict)


class Proposal(Model):
    base_revision: int = Field(gt=0)
    author: Label
    summary: Label
    edits: Edits | None = None
    restore_revision: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def one_source(self) -> Self:
        if (self.edits is None) == (self.restore_revision is None):
            raise ValueError("Provide either edits or a revision to restore")
        return self


class ReplaceProposal(Proposal):
    version: int = Field(gt=0)


class ChangeVersion(Model):
    version: int = Field(gt=0)


class CandidateWrite(BaseModel, extra="forbid"):
    version: int = Field(gt=0)
    request_id: UUID


class Evidence(Model):
    previous_runs: dict[Pipeline, int] = Field(
        default_factory=dict, description="Reject the review if a publication seen during comparison has changed."
    )
    run_ids: dict[Pipeline, int] = Field(default_factory=dict)


class ObjectComparisonRequest(Evidence):
    """Compare all records on selected logical properties. Sample references only narrow the examples."""

    version: int = Field(gt=0)
    object_type: Identifier
    properties: list[Name] | None = Field(default=None, min_length=1, max_length=64)
    sample_refs: list[Annotated[str, Field(min_length=1, max_length=512)]] | None = Field(default=None, min_length=1, max_length=25)

    @model_validator(mode="after")
    def distinct_selections(self) -> Self:
        for selection in (self.properties, self.sample_refs):
            if selection and len(selection) != len(set(selection)):
                raise ValueError("Choose distinct properties and sample references")
        return self


class PropertyComparison(BaseModel):
    previous_column: str
    replacement_column: str
    changed: int


class ObjectExample(BaseModel):
    ref: str
    status: Literal["added", "removed", "changed", "unchanged"]
    before: dict[str, str | int | bool | datetime | None] | None
    after: dict[str, str | int | bool | datetime | None] | None
    changed_properties: list[str]


class ObjectComparison(BaseModel):
    """Totals cover the complete snapshots. Property change counts exclude added and removed objects."""

    change_id: int
    version: int
    base_revision: int
    object_type: str
    key: str
    previous_run: int
    replacement_run: int
    evidence: Evidence
    added: int
    removed: int
    changed: int
    unchanged: int
    properties: dict[str, PropertyComparison]
    examples: list[ObjectExample]
    unmatched_refs: list[str]


class PipelineFinalization(ChangeVersion):
    review_token: str = Field(pattern=r"^[0-9a-f]{64}$")


class Activation(PipelineFinalization, Evidence):
    pass


class RevisionRead(BaseModel):
    id: int
    parent_id: int | None
    author: str
    summary: str
    created_at: datetime


class ModelRead(BaseModel):
    format_version: Literal[1] = 1
    revision: RevisionRead
    definition: Definition


class ProposalRead(BaseModel):
    id: int
    version: int
    state: Literal["draft", "activated", "discarded"]
    created_at: datetime
    updated_at: datetime
    result_revision: int | None
    proposal: Proposal


class Difference(BaseModel):
    section: str
    name: str
    action: Literal["add", "replace", "remove"]
    before: dict | str | None
    after: dict | str | None


class ContractMigration(BaseModel):
    application_id: str
    revision: int
    resources: list[str]


class PolicyMigration(BaseModel):
    pipeline: str
    revision: int
    replacement: str
    binding_id: int
    enabled: bool
    mode: Literal["on_change", "interval"]
    interval_seconds: int | None
    max_input_age_seconds: dict[str, int]


class IdentityCheck(BaseModel):
    object_type: str
    previous_run: int
    replacement_run: int
    existing: int
    missing: int


class Review(BaseModel):
    contract_migrations: list[ContractMigration] = Field(default_factory=list)
    policy_migrations: list[PolicyMigration] = Field(default_factory=list)
    identity_checks: list[IdentityCheck] = Field(default_factory=list)
    retained_runs: dict[str, int] = Field(default_factory=dict)
    run_ids: dict[str, int] = Field(default_factory=dict)
    change_id: int
    version: int
    base_revision: int
    changes: list[Difference]
    affected_pipelines: list[str]
    affected_applications: list[str]
    issues: list[str]
    review_token: str | None
