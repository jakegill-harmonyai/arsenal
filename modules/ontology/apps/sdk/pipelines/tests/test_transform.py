"""Exercise authoring with two generic sources that have the same shape."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, assert_type

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from industrialize.ontology.pipelines import Column, Input, Source, transform


@dataclass(frozen=True)
class Reading:
    value: Column[int] = Column("raw value", 3, pl.Int32(), True)


@dataclass(frozen=True)
class Unit:
    code: Column[str] = Column("code", 4, pl.String(), True)


a = Source("readings.a", 1, Reading())
b = Source("readings.b", 1, Reading())


@transform(id="compare", left=a, right=b)
def compare(left: Input[Reading], *, right: Input[Reading]) -> pl.LazyFrame:
    return pl.concat([frame.frame.select(value=frame.cols.value.expr) for frame in (left, right)])


def test_named_sources_and_signature_are_preserved() -> None:
    frame = pl.DataFrame({"raw value": [4], "unused": [2]}, schema_overrides={"raw value": pl.Int32})
    left = a.bind(frame)
    right = b.bind(frame.lazy())
    assert_type(left, Input[Reading])
    assert_type(right.cols.value, Column[int])
    assert left.frame.collect_schema().names() == ["raw value"]
    assert compare.id == "compare"
    assert compare.inputs == {"left": a, "right": b}
    plan = compare(left, right=right)
    assert_type(plan, pl.LazyFrame)
    assert_frame_equal(plan.collect(), pl.DataFrame({"value": [4, 4]}, schema={"value": pl.Int32}))

    with pytest.raises(TypeError, match="compare.left.*readings.a"):
        compare(right, right=left)


def test_mismatched_declaration_fails_before_the_body_is_called() -> None:
    with pytest.raises(TypeError, match=r"label.data expects Input\[Reading\]"):

        @transform(id="label", data=a)
        def label(data: Input[Unit]) -> pl.LazyFrame:
            raise AssertionError("Must not execute during decoration")


def test_unbound_arguments_are_rejected() -> None:
    with pytest.raises(ValueError, match="declares inputs"):

        @transform(id="bad", other=a)
        def bad(data: Input[Reading]) -> pl.LazyFrame:
            return data.frame


def test_return_type_checked_for_untyped_code() -> None:
    @transform(id="eager", data=a)
    def eager(data: Input[Reading]) -> Any:
        return data.frame.collect()

    with pytest.raises(TypeError, match="eager must return a Polars LazyFrame"):
        eager(a.bind(pl.DataFrame(schema=a.schema)))


def test_binding_checks_required_columns_and_physical_types() -> None:
    with pytest.raises(ValueError, match="raw value is missing"):
        a.bind(pl.LazyFrame({"other": [2]}))
    with pytest.raises(TypeError, match="expects Int32, received Int64"):
        a.bind(pl.LazyFrame({"raw value": [2]}))
    with pytest.raises(ValueError, match="required but contains nulls"):
        a.bind(pl.DataFrame({"raw value": [None]}, schema=a.schema))
