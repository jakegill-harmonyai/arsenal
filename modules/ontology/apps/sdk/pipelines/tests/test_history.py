"""Fold a pipeline's previous result into its next one."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from industrialize.ontology.pipelines import (
    Column,
    Contract,
    Dataset,
    Input,
    Output,
    Parameter,
    Pipeline,
    Project,
    Source,
    refreshed_at,
    retain,
    transform,
)
from industrialize.ontology.pipelines.execute import describe, evaluate


@dataclass(frozen=True)
class Reading:
    meter: Column[str] = Column("meter", 1, pl.String(), True)
    value: Column[int] = Column("value", 2, pl.Int64(), True)


@dataclass(frozen=True)
class Latest:
    meter: Column[str] = Column("meter", None, pl.String(), True)
    value: Column[int] = Column("value", None, pl.Int64(), True)
    is_active: Column[bool] = Column("is_active", None, pl.Boolean(), True)


schema = pl.Schema({"meter": pl.String(), "value": pl.Int64()})
readings = Source("raw.readings", 1, Reading(), key=("meter",))
output = pl.Schema({**schema, "is_active": pl.Boolean()})
pin = Contract.propose(id="latest", version=1, schema=output, key=("meter",), nullable=())
latest = Dataset("dataset.latest", None, Latest(), pin, key=("meter",))


@transform(id="keep_latest", data=readings, previous=latest.previous)
def keep_latest(data: Input[Reading], previous: Input[Latest]) -> pl.LazyFrame:
    return retain(data.frame, previous.frame, on=["meter"], present="is_active")


pipeline = Pipeline(id="latest", outputs=[Output.pinned(source=keep_latest, contract=pin)])


def frame(**values: int) -> pl.DataFrame:
    return pl.DataFrame({"meter": list(values), "value": list(values.values())}, schema=schema)


def test_missing_rows_are_kept_and_marked() -> None:
    first = pipeline.validate({readings.id: frame(a=1, b=2)})["latest"]
    second = pipeline.validate({readings.id: frame(b=3), "previous.latest": first})["latest"]
    assert second.sort("meter").rows() == [("a", 1, False), ("b", 3, True)]
    empty = pipeline.validate({readings.id: frame(), "previous.latest": second})["latest"]
    assert empty.sort("meter").equals(second.sort("meter"))
    back = pipeline.validate({readings.id: frame(a=4), "previous.latest": second})["latest"]
    assert back.sort("meter").rows() == [("a", 4, True), ("b", 3, False)]


def test_previous_is_not_an_upstream_and_belongs_to_its_producer() -> None:
    ((definition),) = describe(Project(pipelines=[pipeline]), "sha256:" + "0" * 64, "app:project")["definitions"]
    assert definition["inputs"]["previous_latest"]["optional"]
    assert not definition["inputs"]["raw_readings"]["optional"]

    other = pin.model_copy(update={"id": "other"})
    with pytest.raises(ValueError, match="which another pipeline produces"):
        Pipeline(id="copy", outputs=[Output.pinned(source=keep_latest, contract=other)]).plan()


def test_image_requires_an_explicit_first_run(tmp_path: Path) -> None:
    def run(absent: list[str]) -> dict:
        (tmp_path / "request.json").write_text(json.dumps({"parameters": {}, "absent": absent}))
        return evaluate(pipeline, tmp_path, tmp_path)["rows"]

    frame(b=3).write_ipc(tmp_path / "raw_readings.arrow")
    assert run(["previous_latest"]) == {"keep_latest": 1}
    with pytest.raises(FileNotFoundError):
        run([])
    frame(a=1).with_columns(is_active=pl.lit(True)).write_ipc(tmp_path / "previous_latest.arrow")
    assert run([]) == {"keep_latest": 2}


def test_instants_are_utc_and_survive_the_command_line() -> None:
    now = datetime(2026, 12, 28, 22, 5, 1, 250, tzinfo=UTC)
    assert refreshed_at.parse(str(now)) == now
    refreshed_at.check(refreshed_at.parse("2026-12-28T17:05:01-05:00"))
    with pytest.raises(ValueError, match="UTC"):
        refreshed_at.check(datetime(2026, 12, 28))
    with pytest.raises(TypeError, match="expects date"):
        Parameter("day", date).check(now)
