"""The installed model is an immutable relational snapshot. Only proposals and the active pointer change."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base


class Revision(Base):
    __tablename__ = "ontology_revisions"
    __table_args__ = (
        UniqueConstraint("catalog", "id"),
        ForeignKeyConstraint(["catalog", "parent_id"], ["ontology_revisions.catalog", "ontology_revisions.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    parent_id: Mapped[int | None]
    author: Mapped[str]
    summary: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.clock_timestamp())


class ActiveRevision(Base):
    __tablename__ = "ontology_active_revisions"
    __table_args__ = (ForeignKeyConstraint(["catalog", "revision"], ["ontology_revisions.catalog", "ontology_revisions.id"]),)

    catalog: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int]


class ChangeSet(Base):
    __tablename__ = "ontology_change_sets"
    __table_args__ = (
        CheckConstraint("state in ('draft', 'discarded', 'activated')", name="change_state"),
        CheckConstraint("(state = 'activated') = (result_revision IS NOT NULL)", name="change_result"),
        ForeignKeyConstraint(["catalog", "result_revision"], ["ontology_revisions.catalog", "ontology_revisions.id"]),
        Index("ix_ontology_change_catalog", "catalog", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog: Mapped[str]
    version: Mapped[int]
    state: Mapped[str]
    proposal: Mapped[dict] = mapped_column(JSONB)
    accepted_token: Mapped[str | None]
    result_revision: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.clock_timestamp())


class Member:
    revision: Mapped[int] = mapped_column(ForeignKey("ontology_revisions.id"), primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)


class InterfaceRow(Member, Base):
    __tablename__ = "ontology_interfaces"


class InterfaceRole(Member, Base):
    __tablename__ = "ontology_interface_roles"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "owner"], ["ontology_interfaces.revision", "ontology_interfaces.name"], name="fk_role_owner"),
        ForeignKeyConstraint(["revision", "target"], ["ontology_interfaces.revision", "ontology_interfaces.name"], name="fk_role_target"),
    )

    owner: Mapped[str] = mapped_column(primary_key=True)
    target: Mapped[str]


class ObjectRow(Member, Base):
    __tablename__ = "ontology_object_types"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "implements"], ["ontology_interfaces.revision", "ontology_interfaces.name"]),
        Index("ix_ontology_implements", "revision", "implements"),
    )

    display_name: Mapped[str | None]
    implements: Mapped[str | None]
    key: Mapped[str]
    title: Mapped[str]


class ObjectInterface(Member, Base):
    """Interfaces beyond the one on the object's own row. Revisions written before this table need no migration."""

    __tablename__ = "ontology_object_interfaces"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "owner"], ["ontology_object_types.revision", "ontology_object_types.name"]),
        ForeignKeyConstraint(["revision", "name"], ["ontology_interfaces.revision", "ontology_interfaces.name"]),
    )

    owner: Mapped[str] = mapped_column(primary_key=True)


class PropertyColumns(Member):
    owner: Mapped[str] = mapped_column(primary_key=True)
    type: Mapped[str]
    nullable: Mapped[bool]
    display_name: Mapped[str | None]


class ObjectProperty(PropertyColumns, Base):
    __tablename__ = "ontology_object_properties"
    __table_args__ = (ForeignKeyConstraint(["revision", "owner"], ["ontology_object_types.revision", "ontology_object_types.name"]),)


class InterfaceProperty(PropertyColumns, Base):
    __tablename__ = "ontology_interface_properties"
    __table_args__ = (ForeignKeyConstraint(["revision", "owner"], ["ontology_interfaces.revision", "ontology_interfaces.name"]),)


class LinkRow(Member, Base):
    __tablename__ = "ontology_link_types"
    __table_args__ = (CheckConstraint("cardinality in ('one_to_one','many_to_one','many_to_many')", name="link_cardinality"),)

    display_name: Mapped[str | None]
    cardinality: Mapped[str]


class Endpoint(Member, Base):
    __tablename__ = "ontology_link_endpoints"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "name"], ["ontology_link_types.revision", "ontology_link_types.name"], name="fk_role_link"),
        ForeignKeyConstraint(["revision", "object_type"], ["ontology_object_types.revision", "ontology_object_types.name"], name="fk_role_type"),
        UniqueConstraint("revision", "object_type", "role", name="uq_ontology_endpoint_role"),
    )

    forward: Mapped[bool] = mapped_column(primary_key=True)
    object_type: Mapped[str]
    role: Mapped[str]


class Output(Member):
    pipeline: Mapped[str]
    fingerprint: Mapped[str]


class ObjectOutput(Output, Base):
    __tablename__ = "ontology_object_outputs"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "name"], ["ontology_object_types.revision", "ontology_object_types.name"]),
        Index("ix_ontology_object_output", "revision", "pipeline"),
    )


class LinkOutput(Output, Base):
    __tablename__ = "ontology_link_outputs"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "name"], ["ontology_link_types.revision", "ontology_link_types.name"]),
        Index("ix_ontology_link_output", "revision", "pipeline"),
    )

    backing: Mapped[str]
    source_field: Mapped[str]
    target_field: Mapped[str]
