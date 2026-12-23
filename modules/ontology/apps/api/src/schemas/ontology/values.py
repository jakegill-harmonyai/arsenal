"""Scalar semantics shared by object definitions, projection checks and run validation."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Annotated, Literal, Self

import pyarrow as pa
import pyarrow.compute as pc
from pydantic import Field, model_validator

from ontology.model import Interface, Kind, Model, Name, UnitCode

Description = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"\S")]
Number = int | Annotated[str, Field(max_length=72, pattern=r"^-?[0-9]+(\.[0-9]+)?$")]
Scalar = int | bool | Annotated[str, Field(max_length=1024)]


class QuantityKind(Model):
    canonical_unit: UnitCode
    description: Description | None = None


class Unit(Model):
    """canonical = value * scale + offset. Exact base-ten coefficients only."""

    quantity_kind: Name
    scale: Number = 1
    offset: Number = 0

    @model_validator(mode="after")
    def check_coefficients(self) -> Self:
        if Decimal(self.scale) <= 0:
            raise ValueError("Unit scale must be positive")
        for value in (self.scale, self.offset):
            number = Decimal(value)
            if number.adjusted() >= 6 or number.as_tuple().exponent < -9:
                raise ValueError("Unit coefficients must fit decimal(15,9)")
        self.scale = format(Decimal(self.scale).normalize(), "f")
        self.offset = format(Decimal(self.offset).normalize(), "f") if Decimal(self.offset) else "0"
        return self


class Range(Model):
    kind: Literal["range"]
    minimum: Scalar | None = None
    maximum: Scalar | None = None


class Length(Model):
    kind: Literal["length"]
    minimum: int | None = Field(default=None, ge=0, le=2147483647)
    maximum: int | None = Field(default=None, ge=0, le=2147483647)


class Pattern(Model):
    kind: Literal["regex"]
    pattern: str = Field(min_length=1, max_length=512)

    @property
    def full_match(self) -> str:
        return r"\A(?:" + self.pattern + r")\z"


class UUIDConstraint(Model):
    kind: Literal["uuid"]


class Enumeration(Model):
    kind: Literal["enum"]
    values: list[Scalar] = Field(min_length=1, max_length=512)


Constraint = Annotated[Range | Length | Pattern | UUIDConstraint | Enumeration, Field(discriminator="kind")]


def parse_scalar(kind: Kind, value: Scalar):
    """Use the same interpretation for declaration checks and comparisons with Iceberg data."""
    if kind == "string" and type(value) is str:
        return value
    if kind == "boolean" and type(value) is bool:
        return value
    if kind == "int" and type(value) is int and -(2**63) <= value < 2**63:
        return value
    if kind == "instant" and isinstance(value, str):
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is not None:
            return instant
    if kind == "decimal" and type(value) in (int, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", str(value)):
        number = Decimal(value)
        if len(number.as_tuple().digits) <= 38 and number.as_tuple().exponent >= -38:
            return number
    raise ValueError(f"Expected a valid {kind} constraint value. Use strings for exact decimals and include offsets on instants.")


def exact_decimal(number: Decimal, precision: int, scale: int) -> Decimal:
    """Iceberg literals must match the stored scale. Reject rounding or overflow."""
    with localcontext() as ctx:
        ctx.prec = precision
        try:
            scaled = number.quantize(Decimal(1).scaleb(-scale))
        except InvalidOperation as exc:
            raise ValueError("Decimal exceeds column precision") from exc
    if scaled != number:
        raise ValueError("Decimal exceeds column scale")
    return scaled


class ValueType(Model):
    base_type: Kind
    description: Description
    quantity_kind: Name | None = None
    canonical_unit: UnitCode | None = None
    constraints: list[Constraint] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def validate_constraints(self) -> Self:
        if (self.quantity_kind is None) != (self.canonical_unit is None):
            raise ValueError("Declare quantity_kind and canonical_unit together")
        if self.quantity_kind and self.base_type not in ("int", "decimal"):
            raise ValueError("Only numeric values can declare units")
        if len({c.kind for c in self.constraints}) != len(self.constraints):
            raise ValueError("Each constraint kind can be declared once")
        for rule in self.constraints:
            if isinstance(rule, (Length, Pattern, UUIDConstraint)) and self.base_type != "string":
                raise ValueError(f"{rule.kind} requires a string")
            if isinstance(rule, Pattern):
                pc.match_substring_regex(pa.array([""]), rule.full_match)
            if isinstance(rule, (Range, Length)):
                if isinstance(rule, Range) and self.base_type not in ("int", "decimal", "instant"):
                    raise ValueError("Ranges require a numeric value or instant")
                kind = "int" if isinstance(rule, Length) else self.base_type
                bounds = [parse_scalar(kind, v) for v in (rule.minimum, rule.maximum) if v is not None]
                if kind == "decimal":
                    for field in ("minimum", "maximum"):
                        if (value := getattr(rule, field)) is not None:
                            setattr(rule, field, str(value))
                if not bounds or bounds != sorted(bounds):
                    raise ValueError("Specify ordered bounds with at least one limit")
            if isinstance(rule, Enumeration):
                if len({parse_scalar(self.base_type, v) for v in rule.values}) != len(rule.values):
                    raise ValueError("Enum values must be distinct")
                if self.base_type == "decimal":
                    rule.values = [str(v) for v in rule.values]
        return self


class FieldRule(Model):
    property: str
    column: Name
    value_type: Interface
    definition: ValueType
