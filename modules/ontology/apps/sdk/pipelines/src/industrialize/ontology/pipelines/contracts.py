"""Bind reviewed physical types to the logical relation accepted by Ontology."""

import re
from pathlib import Path
from typing import Self

import polars as pl
from ontology.model import InputKind, Kind, Model, Name, Relation, UnitCode
from pydantic import Field, model_validator


def _kind(dtype: pl.DataType) -> Kind:
    if dtype.is_decimal():
        return "decimal"
    if dtype in (pl.Int32, pl.Int64):
        return "int"
    if dtype == pl.Boolean:
        return "boolean"
    if dtype == pl.String:
        return "string"
    if isinstance(dtype, pl.Datetime) and dtype.time_zone == "UTC":
        return "instant"
    raise ValueError(f"{dtype} has no supported Ontology output kind")


def input_kind(dtype: pl.DataType) -> InputKind:
    """A source may hold types that a published result may not."""
    if isinstance(dtype, pl.Datetime) and dtype.time_zone is None:
        return "timestamp"
    if dtype == pl.Date:
        return "date"
    return "double" if dtype.is_float() else _kind(dtype)


def _dtype(physical: str) -> pl.DataType:
    """Read back a pinned type name. Never evaluate the pin as code."""
    scalars = {"String": pl.String(), "Int32": pl.Int32(), "Int64": pl.Int64(), "Boolean": pl.Boolean()}
    if physical in scalars:
        return scalars[physical]
    if match := re.fullmatch(r"Decimal\(precision=(\d+), scale=(\d+)\)", physical):
        return pl.Decimal(int(match[1]), int(match[2]))
    for unit in ("ms", "us", "ns"):
        if physical == str(pl.Datetime(unit, "UTC")):
            return pl.Datetime(unit, "UTC")
    raise ValueError(f"{physical} is not a supported pinned type")


class Contract(Model):
    """A reviewed pin. The logical fields and exact physical types travel together."""

    id: Name
    version: int = Field(gt=0)
    relation: Relation
    physical: dict[Name, str]

    @model_validator(mode="after")
    def _coverage(self) -> Self:
        if self.physical.keys() != self.relation.fields.keys():
            raise ValueError("physical types must cover the declared relation")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate_json(path.read_bytes())

    @classmethod
    def propose(
        cls,
        *,
        id: str,
        version: int,
        schema: pl.Schema,
        key: tuple[str, ...],
        nullable: tuple[str, ...],
        units: dict[str, UnitCode] | None = None,
    ) -> Self:
        return cls(
            id=id,
            version=version,
            relation=Relation(
                fields={name: _kind(dtype) for name, dtype in schema.items()},
                key=list(key),
                nullable=list(nullable),
                units=units or {},
            ),
            physical={name: str(dtype) for name, dtype in schema.items()},
        )

    @property
    def columns(self) -> pl.Schema:
        return pl.Schema({name: _dtype(self.physical[name]) for name in self.relation.fields})

    def check_producer(self, produced: Self) -> None:
        """Reject a result this reader's pin cannot describe. An unused addition is compatible."""
        if produced.id != self.id:
            raise ValueError(f"{self.id} cannot read {produced.id}")
        if produced.relation.key != self.relation.key:
            raise ValueError(
                f"{self.id} is keyed by {produced.relation.key}, but its reader expects {self.relation.key}"
            )
        for name, dtype in self.physical.items():
            if produced.physical.get(name) != dtype:
                raise ValueError(
                    f"{self.id}.{name} expects {dtype}, but its producer has {produced.physical.get(name)}"
                )
            if produced.relation.units.get(name) != self.relation.units.get(name):
                raise ValueError(f"{self.id}.{name} changed units")
        if optional := set(produced.relation.nullable) & self.relation.fields.keys() - set(self.relation.nullable):
            raise ValueError(f"{self.id} no longer requires {sorted(optional)}")

    def check_schema(self, actual: pl.Schema) -> None:
        expected = self.relation.fields
        if actual.keys() != expected.keys():
            missing = sorted(expected.keys() - actual.keys())
            extra = sorted(actual.keys() - expected.keys())
            raise ValueError(f"{self.id} output schema mismatch. Missing {missing}, unexpected {extra}")
        for name, dtype in actual.items():
            if str(dtype) != self.physical[name] or _kind(dtype) != expected[name]:
                raise ValueError(f"{self.id}.{name} expects {self.physical[name]} ({expected[name]}), received {dtype}")

    def validate_rows(self, data: pl.DataFrame) -> None:
        """Apply the same required-field and composite-key checks as Ontology's Mapping.validate."""
        self.check_schema(data.schema)
        for name in self.relation.fields.keys() - set(self.relation.nullable):
            if data[name].null_count():
                raise ValueError(f"{self.id}.{name} contains nulls in a required field")
        if data.select(self.relation.key).is_duplicated().any():
            raise ValueError(f"{self.id} duplicate key {self.relation.key}")
