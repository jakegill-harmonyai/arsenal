"""Compose pipelines through reviewed datasets, run parameters and generated step types."""

import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import polars as pl
import pytest
from ontology.model import PythonPlan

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
    transform,
)
from industrialize.ontology.pipelines.execute import describe, evaluate


@dataclass(frozen=True)
class Reading:
    meter: Column[str] = Column("meter", 1, pl.String(), True)
    taken: Column[date | None] = Column("taken", 2, pl.Date(), False)


@dataclass(frozen=True)
class Meters:
    meter: Column[str] = Column("meter", None, pl.String(), True)


readings = Source("raw.readings", 1, Reading(), key=("meter",))
IMAGE = "sha256:" + "0" * 64
since = Parameter("since", date)


@transform(id="recent_meters", data=readings, since=since)
def recent_meters(data: Input[Reading], since: date) -> pl.LazyFrame:
    return data.frame.filter(data.cols.taken.expr >= since).select("meter").unique()


meters_pin = Contract.propose(
    id="meters", version=1, schema=pl.Schema({"meter": pl.String()}), key=("meter",), nullable=()
)
meters = Dataset("dataset.meters", None, Meters(), meters_pin, key=("meter",))
producer = Pipeline(id="meters", outputs=[Output.pinned(source=recent_meters, contract=meters_pin)])


known_pin = Contract.propose(
    id="known", version=1, schema=pl.Schema({"meter": pl.String()}), key=("meter",), nullable=()
)


@transform(id="known_meters", data=readings, meters=meters)
def known_meters(data: Input[Reading], meters: Input[Meters]) -> pl.LazyFrame:
    return data.frame.join(meters.frame, on="meter", how="semi").select("meter")


reader = Pipeline(id="known", outputs=[Output.pinned(source=known_meters, contract=known_pin)])
rows = pl.DataFrame({"meter": ["a", "b"], "taken": [date(2026, 1, 1), date(2025, 1, 1)]})


def test_parameter_is_typed_required_and_recorded_in_the_plan() -> None:
    assert producer.plan().parameters == {"since": since}
    result = producer.validate({readings.id: rows}, parameters={"since": date(2025, 6, 1)})
    assert result["meters"]["meter"].to_list() == ["a"]
    with pytest.raises(ValueError, match="Expected parameters"):
        producer.validate({readings.id: rows})
    with pytest.raises(TypeError, match="expects date, received datetime"):
        producer.validate({readings.id: rows}, parameters={"since": datetime(2025, 6, 1)})
    with pytest.raises(TypeError, match="expects date for parameter since"):

        @transform(id="wrong", data=readings, since=since)
        def wrong(data: Input[Reading], since: str) -> pl.LazyFrame:
            return data.frame


def test_project_orders_pipelines_by_the_datasets_they_read() -> None:
    project = Project(pipelines=[reader, producer])
    assert list(project.upstream()) == ["meters", "known"]
    first, second = describe(project, IMAGE, "app:project")["definitions"]
    assert (first["name"], second["name"]) == ("meters", "known")
    assert second["inputs"].keys() == {"dataset_meters", "raw_readings"}
    assert first["query"]["parameters"] == {"since": "date"}
    (step,) = second["query"]["steps"]
    assert step == {
        "id": "known_meters",
        "operation": "python",
        "inputs": ["raw_readings", "dataset_meters"],
        "fields": {"meter": "String"},
    }
    with pytest.raises(ValueError, match="which no pipeline produces"):
        Project(pipelines=[reader]).upstream()
    with pytest.raises(ValueError, match="more than one producer"):
        Project(pipelines=[producer, Pipeline(id="other", outputs=producer.outputs)])


def test_reader_accepts_an_addition_but_not_a_changed_grain() -> None:
    schema = pl.Schema({"meter": pl.String(), "site": pl.String()})
    wider = Contract.propose(id="meters", version=2, schema=schema, key=("meter",), nullable=("site",))
    regrained = Contract.propose(id="meters", version=2, schema=schema, key=("meter", "site"), nullable=())
    meters.contract.check_producer(wider)
    with pytest.raises(ValueError, match="keyed by"):
        meters.contract.check_producer(regrained)


def test_image_reads_each_input_by_name_and_never_skips_one(tmp_path: Path) -> None:
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"parameters": {}, "absent": []}))
    pl.DataFrame({"meter": ["a"]}).write_ipc(tmp_path / "dataset_meters.arrow")
    rows.write_ipc(tmp_path / "raw_readings.arrow")
    report = evaluate(reader, tmp_path, tmp_path)
    assert report["rows"] == {"known_meters": 1}
    assert report["samples"]["known_meters"] == {"fields": ["meter"], "rows": [{"meter": "a"}]}
    assert pl.read_ipc(tmp_path / "result.arrow", memory_map=False)["meter"].to_list() == ["a"]
    request.write_text(json.dumps({"parameters": {}, "absent": ["dataset_meters"]}))
    with pytest.raises(ValueError, match="dataset.meters was not supplied"):
        evaluate(reader, tmp_path, tmp_path)


STEPS = """
import polars as pl
from industrialize.ontology.pipelines import Column, Input, Output, Pipeline, Project, Source, transform
from dataclasses import dataclass
from generated import steps

@dataclass(frozen=True)
class Raw:
    value: Column[int] = Column("value", 1, pl.Int64(), True)

raw = Source("raw.values", 1, Raw())

@transform(id="first_step", data=raw)
def first_step(data: Input[Raw]) -> pl.LazyFrame:
    return data.frame.select(doubled=data.cols.value.expr * 2)

@transform(id="second_step", data=first_step)
def second_step(data: Input[steps.FirstStep]) -> pl.LazyFrame:
    return data.frame.select(total=data.cols.doubled.expr.sum())

@transform(id="third_step", data=second_step)
def third_step(data: Input[steps.SecondStep]) -> pl.LazyFrame:
    return data.frame.select(total=data.cols.total.expr + 1)

project = Project(pipelines=[Pipeline(id="chain", outputs=[Output(id="totals", source=third_step, key=("total",))])])
"""


def test_chained_steps_generate_without_an_existing_module(tmp_path: Path) -> None:
    (tmp_path / "chain.py").write_text(STEPS)
    (tmp_path / "generated").mkdir()

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        program = "from industrialize.ontology.pipelines.codegen import types_main; types_main()"
        command = [sys.executable, "-c", program, "chain:project", "--output", "generated/steps.py", *args]
        return subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)

    assert run().returncode == 0
    code = (tmp_path / "generated/steps.py").read_text()
    assert "class FirstStep:" in code and "class SecondStep:" in code and "ThirdStep" not in code
    assert run("--check").returncode == 0
    subprocess.run([sys.executable, "-c", "from chain import project; project.upstream()"], cwd=tmp_path, check=True)

    # Regeneration must not depend on the now stale module.
    (tmp_path / "chain.py").write_text(STEPS.replace("doubled", "scaled"))
    assert run("--check").returncode != 0
    assert run().returncode == 0
    subprocess.run([sys.executable, "-c", "from chain import project; project.upstream()"], cwd=tmp_path, check=True)


def test_a_date_can_default_to_today():
    @transform(id="recent_meters", data=readings, day=Parameter("day", date, default="today"))
    def recent(data: Input[Reading], day: date) -> pl.LazyFrame:
        return data.frame.filter(data.cols.taken.expr >= day).select("meter").unique()

    daily = Pipeline(id="meters", outputs=[Output.pinned(source=recent, contract=meters_pin)])
    query = daily.definition(IMAGE, "project:project").query
    assert isinstance(query, PythonPlan) and query.defaults == {"day": "today"}
    with pytest.raises(TypeError, match="to default to today"):
        Parameter("count", int, default="today")
