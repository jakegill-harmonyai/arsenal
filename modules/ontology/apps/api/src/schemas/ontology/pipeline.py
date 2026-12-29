"""Typed transformation requests. No executable expression is accepted from a caller."""

from typing import Literal

from pydantic import Field

from ontology.model import Input, Model, Name, Operation, PythonPlan, Relation
from src.schemas.ontology.catalog import PipelineDefinition


class OutputSpec(Model):
    step: Name
    key: list[Name] = Field(min_length=1)


class PipelineSpec(Model):
    name: Name
    inputs: dict[Name, Input] = Field(min_length=1, max_length=32)
    steps: list[Operation] = Field(min_length=1, max_length=64)
    output: OutputSpec


class PipelineDraftEdit(Model):
    version: int = Field(gt=0)
    spec: PipelineSpec


class PipelineDraftRead(Model):
    id: int
    version: int
    state: Literal["draft", "finalized", "discarded"]
    spec: PipelineSpec
    pipeline: str | None


class PipelineCheck(Model):
    version: int
    output: Relation | None
    lineage: dict[str, list[str]]
    issues: list[str]
    review_token: str | None


class StepRead(Model):
    """Columns inferred for one step. A null key means its rows may repeat."""

    fields: dict[str, str]
    nullable: list[str]
    key: list[str] | None
    lineage: dict[str, list[str]]


class PipelineRead(Model):
    lineage: dict[str, list[str]] | None
    definition: PipelineDefinition
    spec: PipelineSpec | None
    # The steps of a pipeline that runs its own code. The code itself stays in the image.
    plan: PythonPlan | None = None
    compiler: str | None
    fingerprint: str
    retired: bool
    bindings: list[int]
    dependents: list[str]
    steps: dict[str, StepRead] = Field(default_factory=dict)
