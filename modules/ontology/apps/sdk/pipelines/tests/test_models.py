"""A transform asks a model like it reads any other input. The fake runner stands in for the real one."""

import json
from dataclasses import dataclass
from typing import Literal

import polars as pl
import pytest
from pydantic import BaseModel, PositiveInt

from industrialize.ontology.pipelines import (
    Column,
    Contract,
    Input,
    Model,
    Output,
    Pipeline,
    Questions,
    Reply,
    Source,
    preview,
    transform,
)


@dataclass(frozen=True)
class ItemColumns:
    item_no: Column[str] = Column("item_no", 1, pl.String(), True)
    name: Column[str | None] = Column("name", 2, pl.String(), False)


class Reading(BaseModel):
    label: Literal["carton", "tin"]
    count: PositiveInt | None


ITEMS = Source("items", 1, ItemColumns())
SMALL = Model("vendor/small")


@transform(id="read_items", items=ITEMS, model=SMALL)
def read_items(items: Input[ItemColumns], model: Model) -> pl.LazyFrame:
    named = pl.when(items.cols.name.expr.is_not_null()).then(pl.struct(name=items.cols.name.expr))
    reading = model.ask("What is it?", named, Reading)
    return items.frame.select(items.cols.item_no.expr, reading=reading).select(
        "item_no",
        label=pl.col("reading").struct.field("answer").struct.field("label"),
        count=pl.col("reading").struct.field("answer").struct.field("count"),
        error=pl.col("reading").struct.field("error"),
    )


ROWS = pl.DataFrame(
    {"item_no": ["1", "2", "3", "4", "5"], "name": ["12CT CARTON", "12CT CARTON", None, "GLUE", "0CT TIN"]}
)


class Runner:
    def __init__(self) -> None:
        self.asked: list[Questions] = []

    def __call__(self, questions: Questions) -> list[Reply]:
        self.asked.append(questions)
        said = {
            "12CT CARTON": Reply(answer='{"label": "carton", "count": 12}', error=None),
            "GLUE": Reply(answer='{"label": "glue", "count": null}', error=None),
            "0CT TIN": Reply(answer='{"label": "tin", "count": 0}', error=None),
        }
        return [said[json.loads(item)["name"]] for item in questions["inputs"]]


def test_answers_become_typed_columns_and_a_bad_one_keeps_its_reason():
    runner = Runner()
    rows = preview(read_items, {"items": ROWS}, ask=runner)
    assert rows["label"].to_list() == ["carton", "carton", None, None, None]
    assert rows["count"].to_list() == [12, 12, None, None, None]
    assert rows["error"].to_list() == [
        None,
        None,
        None,
        "label: Input should be 'carton' or 'tin'",
        "count: Input should be greater than 0",
    ]
    # Two items share a name and one has none. Each name is asked once.
    ((asked),) = runner.asked
    assert [json.loads(item) for item in asked["inputs"]] == [
        {"name": "12CT CARTON"},
        {"name": "GLUE"},
        {"name": "0CT TIN"},
    ]
    assert asked.get("schema") == {
        "type": "object",
        "properties": {
            "label": {"type": "string", "enum": ["carton", "tin"]},
            "count": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        },
        "required": ["label", "count"],
        "additionalProperties": False,
    }


def test_planning_resolves_the_answer_types_without_asking():
    contract = Contract.propose(
        id="readings",
        version=1,
        schema=pl.Schema({"item_no": pl.String, "label": pl.String, "count": pl.Int64, "error": pl.String}),
        key=("item_no",),
        nullable=("label", "count", "error"),
    )
    pipeline = Pipeline(id="readings", outputs=[Output.pinned(source=read_items, contract=contract)])
    assert pipeline.plan().models == ("vendor/small",)
    with pytest.raises(ValueError, match="No runner answers for vendor/small"):
        pipeline.validate({"items": ROWS})


def test_an_unreachable_model_stops_the_run():
    def unreachable(questions: Questions) -> list[Reply]:
        raise ConnectionError("model unreachable")

    with pytest.raises(ConnectionError, match="model unreachable"):
        preview(read_items, {"items": ROWS}, ask=unreachable)


def test_fallbacks_are_declared_and_reach_the_runner():
    model = Model("vendor/small", fallback_models=["other/small", "third/small"])

    @transform(id="read_again", items=ITEMS, model=model)
    def read_again(items: Input[ItemColumns], model: Model) -> pl.LazyFrame:
        reading = model.ask("What is it?", pl.struct(name=items.cols.name.expr), Reading)
        return items.frame.select("item_no", error=reading.struct.field("error"))

    schema = pl.Schema({"item_no": pl.String, "error": pl.String})
    contract = Contract.propose(id="readings", version=1, schema=schema, key=("item_no",), nullable=("error",))
    pipeline = Pipeline(id="readings", outputs=[Output.pinned(source=read_again, contract=contract)])
    assert pipeline.plan().models == ("other/small", "third/small", "vendor/small")
    runner = Runner()
    preview(read_again, {"items": ROWS.drop_nulls()}, ask=runner)
    assert runner.asked[0].get("fallback_models") == ["other/small", "third/small"]
    with pytest.raises(ValueError, match="different fallback models"):
        Model("vendor/small", fallback_models=["vendor/small"])


def test_a_choice_is_a_probability_per_option_and_an_unusable_one_is_empty():
    asked: list[Questions] = []
    replies = [
        Reply(answer='{"carton": 0.9, "tin": 0.1, "sack": 0.4}', error=None),
        Reply(answer=None, error="No choice"),
    ]

    def runner(questions: Questions) -> list[Reply]:
        asked.append(questions)
        return [replies.pop(0)]

    options = {"carton": "A printed box.", "tin": "A metal box."}
    model = SMALL.bind(runner)
    assert model.choose("Which is it?", {"name": "12CT"}, options) == {"carton": 0.9, "tin": 0.1}
    assert model.choose("Which is it?", {"name": "GLUE"}, options) == {}
    assert asked[0] == {
        "model": "vendor/small",
        "prompt": "Which is it?",
        "options": options,
        "inputs": ['{"name": "12CT"}'],
    }
