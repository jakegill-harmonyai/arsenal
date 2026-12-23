"""Revision-local identities, constraints and property references. No changes to legacy rows."""

from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Numeric
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base
from src.models.ontology.management import Member


class QuantityKindRow(Member, Base):
    __tablename__ = "ontology_quantity_kinds"

    canonical_unit: Mapped[str]
    description: Mapped[str | None]


class UnitRow(Member, Base):
    __tablename__ = "ontology_units"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "quantity_kind"], ["ontology_quantity_kinds.revision", "ontology_quantity_kinds.name"]),
        CheckConstraint("scale > 0", name="positive_unit_scale"),
    )

    quantity_kind: Mapped[str]
    scale: Mapped[Decimal] = mapped_column(Numeric(15, 9))
    offset: Mapped[Decimal] = mapped_column(Numeric(15, 9))


class ValueTypeRow(Member, Base):
    __tablename__ = "ontology_value_types"
    __table_args__ = (
        ForeignKeyConstraint(["revision", "quantity_kind"], ["ontology_quantity_kinds.revision", "ontology_quantity_kinds.name"]),
        ForeignKeyConstraint(["revision", "canonical_unit"], ["ontology_units.revision", "ontology_units.name"]),
        CheckConstraint("(quantity_kind IS NULL) = (canonical_unit IS NULL)", name="paired_unit"),
    )

    base_type: Mapped[str]
    description: Mapped[str]
    quantity_kind: Mapped[str | None]
    canonical_unit: Mapped[str | None]


class ConstraintRow(Member, Base):
    __tablename__ = "ontology_value_constraints"
    __table_args__ = (ForeignKeyConstraint(["revision", "name"], ["ontology_value_types.revision", "ontology_value_types.name"]),)

    position: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    minimum: Mapped[str | None]
    maximum: Mapped[str | None]
    pattern: Mapped[str | None]


class EnumMember(Member, Base):
    __tablename__ = "ontology_value_enum_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["revision", "name", "position"],
            ["ontology_value_constraints.revision", "ontology_value_constraints.name", "ontology_value_constraints.position"],
        ),
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    ordinal: Mapped[int] = mapped_column(primary_key=True)
    value: Mapped[str]


def _references(properties):
    return (
        ForeignKeyConstraint(["revision", "owner", "name"], [f"{properties}.{c}" for c in ("revision", "owner", "name")]),
        ForeignKeyConstraint(["revision", "value_type"], ["ontology_value_types.revision", "ontology_value_types.name"]),
    )


class ObjectValueType(Member, Base):
    __tablename__ = "ontology_object_value_types"
    __table_args__ = _references("ontology_object_properties")

    owner: Mapped[str] = mapped_column(primary_key=True)
    value_type: Mapped[str]


class InterfaceValueType(Member, Base):
    __tablename__ = "ontology_interface_value_types"
    __table_args__ = _references("ontology_interface_properties")

    owner: Mapped[str] = mapped_column(primary_key=True)
    value_type: Mapped[str]


class PipelineUnits(Base):
    """Resolve coefficients from the same registry when rebuilding a frozen graph."""

    __tablename__ = "ontology_pipeline_units"
    pipeline: Mapped[int] = mapped_column(ForeignKey("ontology_pipeline_versions.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(ForeignKey("ontology_revisions.id"))


class CandidateRules(Base):
    """Immutable worker instructions for a draft that may be edited before the job runs."""

    __tablename__ = "ontology_candidate_rules"
    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_candidates.run_id"), primary_key=True)
    rules: Mapped[dict] = mapped_column(JSONB)
