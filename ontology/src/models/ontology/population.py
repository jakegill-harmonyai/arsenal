"""Pipeline versions, field assignments and publication receipts in one installation."""

from uuid import UUID

from sqlalchemy import ForeignKey, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base


class PipelineDraft(Base):
    __tablename__ = "ontology_pipeline_drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str] = mapped_column(index=True)
    version: Mapped[int]
    state: Mapped[str]
    spec: Mapped[dict] = mapped_column(JSONB)
    pipeline: Mapped[str | None]
    token: Mapped[str | None]


class PipelineVersion(Base):
    __tablename__ = "ontology_pipeline_versions"
    __table_args__ = (UniqueConstraint("catalog", "name", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    name: Mapped[str]
    version: Mapped[int]
    compiler: Mapped[str]
    fingerprint: Mapped[str]
    output_step: Mapped[str]
    retired: Mapped[bool] = mapped_column(default=False)

    @property
    def identifier(self):
        return f"{self.name}@{self.version}"


class PipelineNode(Base):
    __tablename__ = "ontology_pipeline_nodes"
    pipeline: Mapped[int] = mapped_column(ForeignKey("ontology_pipeline_versions.id"), primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int]
    operation: Mapped[str]
    settings: Mapped[dict] = mapped_column(JSONB)


class PipelineEdge(Base):
    __tablename__ = "ontology_pipeline_edges"
    __table_args__ = (
        ForeignKeyConstraint(["pipeline", "node"], ["ontology_pipeline_nodes.pipeline", "ontology_pipeline_nodes.name"], name="fk_step_child"),
        ForeignKeyConstraint(["pipeline", "source"], ["ontology_pipeline_nodes.pipeline", "ontology_pipeline_nodes.name"], name="fk_step_parent"),
    )
    pipeline: Mapped[int] = mapped_column(primary_key=True)
    node: Mapped[str] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(primary_key=True)
    source: Mapped[str]


class PipelineField(Base):
    __tablename__ = "ontology_pipeline_fields"
    __table_args__ = (ForeignKeyConstraint(["pipeline", "node"], ["ontology_pipeline_nodes.pipeline", "ontology_pipeline_nodes.name"]),)
    pipeline: Mapped[int] = mapped_column(primary_key=True)
    node: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int]
    kind: Mapped[str]
    nullable: Mapped[bool]
    key_order: Mapped[int | None]


class OutputBinding(Base):
    __tablename__ = "ontology_output_bindings"
    revision: Mapped[int] = mapped_column(ForeignKey("ontology_revisions.id"), primary_key=True)
    pipeline: Mapped[str] = mapped_column(primary_key=True)
    binding_id: Mapped[int] = mapped_column(ForeignKey("ontology_bindings.id"))


class FieldAssignment(Base):
    __tablename__ = "ontology_field_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["revision", "owner", "name"],
            ["ontology_object_properties.revision", "ontology_object_properties.owner", "ontology_object_properties.name"],
        ),
        ForeignKeyConstraint(["revision", "owner"], ["ontology_object_outputs.revision", "ontology_object_outputs.name"]),
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    column: Mapped[str]


class Candidate(Base):
    __tablename__ = "ontology_candidates"
    __table_args__ = (UniqueConstraint("change", "version", "request_id", "pipeline"),)
    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"), primary_key=True)
    change: Mapped[int] = mapped_column(ForeignKey("ontology_change_sets.id"))
    version: Mapped[int]
    request_id: Mapped[UUID]
    pipeline: Mapped[str]
    expected_run: Mapped[int | None]
    endpoint_keys: Mapped[dict] = mapped_column(JSONB)


class Selection(Base):
    __tablename__ = "ontology_publication_selections"
    catalog: Mapped[str] = mapped_column(primary_key=True)
    pipeline: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(ForeignKey("ontology_revisions.id"))
    binding_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_bindings.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_runs.id"))


class Promotion(Base):
    __tablename__ = "ontology_promotions"
    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(ForeignKey("ontology_revisions.id"))


class ConnectionProfile(Base):
    __tablename__ = "ontology_connection_profiles"
    catalog: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    profile: Mapped[str | None]
    version: Mapped[int]


class ResourceVersion(Base):
    __tablename__ = "ontology_resource_versions"
    __table_args__ = (ForeignKeyConstraint(["catalog", "connection"], ["ontology_connection_profiles.catalog", "ontology_connection_profiles.name"]),)
    catalog: Mapped[str] = mapped_column(primary_key=True)
    connection: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    definition: Mapped[dict] = mapped_column(JSONB)
    retired: Mapped[bool] = mapped_column(default=False)


class RevisionPublication(Base):
    """The active publication when a model revision was superseded, including routine refreshes."""

    __tablename__ = "ontology_revision_publications"
    revision: Mapped[int] = mapped_column(ForeignKey("ontology_revisions.id"), primary_key=True)
    pipeline: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"))
