'''Public descriptions of installed pipeline definitions, object types and source snapshots.'''

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from ontology import model
from ontology.connectors import Connection, SQLProfile
from ontology.model import Input, Measure, Model, Name, Relation, Relationship, Snapshot, TableName


class ObjectType(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str
    interfaces: list[str] = Field(default_factory=list)
    targets: dict[Name, str] = Field(default_factory=dict)
    inverses: dict[Name, Name] = Field(default_factory=dict)


class LinkBinding(Model):
    '''Bind the columns of a published pair to installed object types.'''

    pipeline: str
    source: str
    target: str
    source_field: Name
    target_field: Name
    forward: Name
    reverse: Name


class LinkType(LinkBinding):
    '''Traversal roles are local to each endpoint. Cardinality reads from source to target.'''

    name: str
    backing: Literal["foreign_key", "join_table"]
    cardinality: Literal["one_to_one", "many_to_one", "many_to_many"]


class OntologySeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    types: dict[str, ObjectType] = Field(default_factory=dict)
    links: dict[str, LinkBinding] = Field(default_factory=dict)


class ModelProvider(model.Model):
    """Who answers the questions pipelines ask a language model. The key stays in the worker's environment."""

    provider: Literal["openrouter"]
    key_env: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")


class Registry(OntologySeed):
    sql_profiles: dict[Name, SQLProfile] = Field(default_factory=dict)
    tables: list[TableName]
    connections: dict[Name, Connection] = Field(default_factory=dict)
    pipeline_definitions: list[str] = Field(validation_alias=AliasChoices("pipeline_definitions", "contracts"))
    runtimes: str
    models: ModelProvider | None = None


class PipelineDefinition(BaseModel):
    id: str
    interface: str | None
    inputs: dict[str, Input]
    output: Relation
    relationships: dict[str, Relationship]
    measures: dict[str, Measure]
    engines: list[model.EngineName]

    @classmethod
    def from_model(cls, definition: model.PipelineDefinition, runtimes: model.Runtimes) -> "PipelineDefinition":
        '''Clients can inspect requirements without receiving executable SQL.'''
        return cls(
            id=definition.identifier,
            interface=definition.interface,
            inputs=definition.inputs,
            output=definition.output,
            measures=definition.measures,
            relationships=definition.relationships,
            engines=runtimes.engines_for(definition),
        )


class RuntimeRead(BaseModel):
    name: str
    engine: str
    configured: bool


class SnapshotRead(BaseModel):
    '''Iceberg IDs can exceed the precision of JavaScript numbers.'''

    table: str
    uuid: str
    snapshot_id: str

    @classmethod
    def to_snapshot_read(cls, snapshot: Snapshot) -> "SnapshotRead":
        '''Decimal strings preserve the full Iceberg snapshot ID in browsers.'''
        return cls(table=snapshot.table, uuid=snapshot.uuid, snapshot_id=str(snapshot.snapshot_id))


class SourcePreviewRead(BaseModel):
    model_config = ConfigDict(ser_json_bytes="base64")
    rows: list[dict[str, Any]]
    truncated: bool


class SourceRead(BaseModel):
    snapshot: SnapshotRead
    fields: dict[str, str]
    committed_at: datetime
    preview: SourcePreviewRead | None = None
