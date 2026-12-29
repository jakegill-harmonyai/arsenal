"""Typed references to a pinned, flat input schema."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Generic, Literal, TypeVar

import polars as pl
from ontology.model import SUBMITTED_AT, Name
from ontology.model import Input as Relation
from pydantic import TypeAdapter

from .contracts import Contract, input_kind

# An input is read-only. A transform may bind different column types by name.
Cols_co = TypeVar("Cols_co", covariant=True)


@dataclass(frozen=True)
class Column[T]:
    """T includes None for optional fields and inferred fields with unknown nullability."""

    name: str
    field_id: int | None
    dtype: pl.DataType
    required: bool | None

    @property
    def expr(self) -> pl.Expr:
        # Iceberg names may contain characters that pl.col treats as wildcards.
        return pl.selectors.by_name(self.name).as_expr()


@dataclass(frozen=True)
class Source(Generic[Cols_co]):  # noqa: UP046 - explicit covariance for recursive types
    """A logical input. Only the deployment knows its physical table location."""

    id: str
    schema_id: int | None
    cols: Cols_co
    key: tuple[str, ...] = field(default=(), kw_only=True)

    @property
    def name(self) -> str:
        """The input's name in the pipeline definition, where a dot is not allowed."""
        return self.id.replace(".", "_")

    @property
    def relation(self) -> Relation:
        """What the deployment must supply. It checks this before the image starts."""
        columns = self._columns()
        return Relation(
            fields={column.name: input_kind(column.dtype) for column in columns},
            key=list(self.key),
            nullable=[column.name for column in columns if not column.required],
        )

    @property
    def schema(self) -> pl.Schema:
        return pl.Schema({column.name: column.dtype for column in self._columns()})

    def _columns(self) -> tuple[Column[object], ...]:
        return tuple(vars(self.cols).values())

    def bind(self, frame: pl.DataFrame | pl.LazyFrame) -> Input[Cols_co]:
        """Check the input projection without collecting a lazy frame."""
        actual = frame.collect_schema()
        for column in self._columns():
            field = f"{self.id}.{column.name}"
            if column.name not in actual:
                raise ValueError(f"{field} is missing")
            dtype = actual[column.name]
            if not dtype.is_(column.dtype):
                raise TypeError(f"{field} expects {column.dtype}, received {dtype}")
            if isinstance(frame, pl.DataFrame) and column.required and frame[column.name].null_count():
                raise ValueError(f"{field} is required but contains nulls")
        return Input(self, frame.lazy().select(pl.selectors.by_name(*self.schema.names())))


@dataclass(frozen=True)
class Input(Generic[Cols_co]):  # noqa: UP046 - explicit covariance for recursive types
    """A local frame and its typed columns. Construct with source.bind(frame)."""

    source: Source[Cols_co]
    frame: pl.LazyFrame

    @property
    def cols(self) -> Cols_co:
        return self.source.cols


@dataclass(frozen=True)
class Dataset(Source[Cols_co]):
    """Another pipeline's reviewed output. Each run pins the exact upstream run it reads."""

    contract: Contract

    @staticmethod
    def load[C](path: Path, cols: C) -> Dataset[C]:
        contract = Contract.load(path)
        dataset = Dataset(f"dataset.{contract.id}", None, cols, contract, key=tuple(contract.relation.key))
        try:
            contract.check_schema(dataset.schema)
        except ValueError as exc:
            raise ValueError(f"Stale columns for {path.name}. Run ontology-datasets. {exc}") from exc
        return dataset

    @property
    def previous(self) -> Previous[Cols_co]:
        """What the producing pipeline returned last time. Only that pipeline may read it."""
        return Previous(f"previous.{self.contract.id}", None, self.cols, self.contract, key=self.key)


@dataclass(frozen=True)
class Previous(Source[Cols_co]):
    """A pipeline's own last result, empty on its first run. Each run pins the exact one it continues."""

    contract: Contract

    @property
    def relation(self) -> Relation:
        return super().relation.model_copy(update={"optional": True})


# Planning resolves column types only. Any value of the declared type gives the same schema.
_PLANNING = {date: date(2000, 1, 1), datetime: datetime(2000, 1, 1, tzinfo=UTC), int: 1, str: ""}


@dataclass(frozen=True)
class Parameter[T: (date, datetime, int, str)]:
    """A business value chosen for each run and recorded with it.

    A date can default to today, the day the run was submitted in UTC. Its
    pipeline can then refresh on its own, and a chosen day still wins.
    """

    id: str
    type: type[T]
    default: Literal["today"] | None = None

    def __post_init__(self) -> None:
        TypeAdapter(Name).validate_python(self.id)
        if self.type not in _PLANNING:
            raise TypeError(f"{self.id} must be a date, datetime, int or str")
        if self.default is not None and self.type is not date:
            raise TypeError(f"{self.id} must be a date to default to today")

    @property
    def kind(self) -> Literal["date", "datetime", "int", "str"]:
        return self.type.__name__  # type: ignore[return-value]

    def check(self, value: object) -> None:
        # A datetime is also a date, and a boolean is also an int.
        if type(value) is not self.type:
            raise TypeError(f"{self.id} expects {self.type.__name__}, received {type(value).__name__}")
        if isinstance(value, datetime) and value.tzinfo is not UTC:
            raise ValueError(f"{self.id} must be a UTC datetime")

    def parse(self, value: str) -> date | datetime | int | str:
        if self.type is datetime:
            return datetime.fromisoformat(value).astimezone(UTC)
        return date.fromisoformat(value) if self.type is date else self.type(value)  # type: ignore[call-arg]


# The time the run was submitted. A replay repeats the original time.
refreshed_at = Parameter(SUBMITTED_AT, datetime)


def class_name(identifier: str) -> str:
    return "".join(part.capitalize() for part in identifier.split("_"))


class PendingColumns:
    """Stand in for a step's columns while their types are being generated."""

    def resolve(self, schema: pl.Schema) -> None:
        vars(self).clear()
        vars(self).update({name: Column(name, None, dtype, None) for name, dtype in schema.items()})
