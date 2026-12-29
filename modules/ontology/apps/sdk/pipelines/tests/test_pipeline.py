"""Test through the same planning and validation interface as authored projects."""

from dataclasses import dataclass

import polars as pl
import pytest

from industrialize.ontology.pipelines import Column, Contract, Input, Output, Pipeline, Source, infer_steps, transform
from industrialize.ontology.pipelines.codegen import generate_datasets, generate_types


@dataclass(frozen=True)
class Readings:
    meter: Column[str] = Column("meter", 1, pl.String(), True)
    sequence: Column[int] = Column("sequence", 2, pl.Int32(), True)
    amount: Column[int | None] = Column("amount", 3, pl.Int32(), False)


readings = Source("raw.readings", 1, Readings())
key = ("meter", "sequence")


@transform(id="filtered", data=readings)
def filtered(data: Input[Readings]) -> pl.LazyFrame:
    return data.frame.filter(data.cols.sequence.expr > 0)


@dataclass(frozen=True)
class Filtered:
    __step_id__ = "filtered"
    meter: Column[str | None] = Column("meter", None, pl.String(), None)
    sequence: Column[int | None] = Column("sequence", None, pl.Int32(), None)
    amount: Column[int | None] = Column("amount", None, pl.Int32(), None)


@transform(id="scaled", data=filtered)
def scaled(data: Input[Filtered]) -> pl.LazyFrame:
    return data.frame.with_columns(amount=data.cols.amount.expr * 2)


def sample() -> pl.DataFrame:
    return pl.DataFrame({"meter": ["a", "a", "b"], "sequence": [1, 2, 1], "amount": [1, 2, 3]}, schema=readings.schema)


def proposal() -> Contract:
    draft = Pipeline(id="meter_readings", outputs=[Output(id="samples", source=scaled, key=key)])
    return draft.plan().propose("samples", version=1, nullable=(), units={"amount": "kg"})


def reserved() -> Contract:
    return Contract.propose(id="samples", version=1, schema=pl.Schema({"pl": pl.Int64()}), key=("pl",), nullable=())


def pinned() -> Pipeline:
    return Pipeline(id="meter_readings", outputs=[Output.pinned(source=scaled, contract=proposal())])


def test_draft_to_reviewed_contract() -> None:
    pipeline = pinned()
    plan = pipeline.plan()
    assert list(plan.steps) == ["filtered", "scaled"]
    assert plan.steps == infer_steps(scaled)
    assert plan.dependencies == {"filtered": {"data": "raw.readings"}, "scaled": {"data": "filtered"}}
    assert proposal().relation.model_dump() == {
        "fields": {"meter": "string", "sequence": "int", "amount": "int"},
        "units": {"amount": "kg"},
        "key": ["meter", "sequence"],
        "nullable": [],
    }
    assert pipeline.validate({readings.id: sample()})["samples"]["amount"].to_list() == [2, 4, 6]


def test_branching_output_plans_reuse_the_same_upstream_step() -> None:
    another = Output(id="original", source=filtered, key=key)
    graph = Pipeline(id="measurements", outputs=[*pinned().outputs, another])
    assert list(graph.plan().steps) == ["filtered", "scaled"]
    with pytest.raises(ValueError, match="Pin the reviewed"):
        graph.validate({readings.id: sample()})
    with pytest.raises(ValueError, match="distinct named outputs"):
        Pipeline(id="measurements", outputs=[another, another])


def test_reject_missing_and_unknown_sources() -> None:
    with pytest.raises(ValueError, match="Expected fixtures"):
        pinned().validate({"raw.other": sample()})


def test_duplicate_composite_keys_and_null_in_required_output() -> None:
    with pytest.raises(ValueError, match="duplicate key"):
        pinned().validate({readings.id: pl.concat([sample(), sample().head(1)])})
    data = sample().with_columns(amount=pl.lit(None, dtype=pl.Int32))
    with pytest.raises(ValueError, match="amount.*required"):
        pinned().validate({readings.id: data})


def test_contract_change_does_not_modify_pinned_selection() -> None:
    earlier = proposal()
    old = earlier.model_dump_json()
    with pytest.raises(ValueError, match="Missing.*amount"):
        earlier.check_schema(sample().drop("amount").schema)
    with pytest.raises(ValueError, match="Int32.*Int64"):
        earlier.check_schema(sample().with_columns(pl.col("amount").cast(pl.Int64)).schema)
    assert earlier.model_dump_json() == old


def test_ontology_relation_rejects_nullable_keys_and_units_on_text() -> None:
    plan = pinned().plan()
    with pytest.raises(ValueError, match="distinct and required"):
        plan.propose("samples", version=1, nullable=("sequence",))
    with pytest.raises(ValueError, match="numeric field"):
        plan.propose("samples", version=1, nullable=(), units={"meter": "kg"})


def test_invalid_expression_fails_during_schema_only_planning() -> None:
    @transform(id="bad", rows=readings)
    def bad(rows: Input[Readings]) -> pl.LazyFrame:
        return rows.frame.select("absent")

    with pytest.raises(ValueError, match="Cannot resolve bad"):
        infer_steps(bad)


def test_wrong_parent_and_stale_columns_are_rejected() -> None:
    @transform(id="other", rows=readings)
    def other(rows: Input[Readings]) -> pl.LazyFrame:
        return rows.frame

    with pytest.raises(TypeError, match="columns for step other"):

        @transform(id="invalid", rows=other)
        def invalid(rows: Input[Filtered]) -> pl.LazyFrame:
            return rows.frame

    @transform(id="filtered", rows=readings)
    def changed(rows: Input[Readings]) -> pl.LazyFrame:
        return rows.frame.drop("meter")

    @transform(id="consumer", rows=changed)
    def consumer(rows: Input[Filtered]) -> pl.LazyFrame:
        return rows.frame

    with pytest.raises(ValueError, match="stale columns"):
        infer_steps(consumer)
    with pytest.raises(ValueError, match="Duplicate transform ID"):
        infer_steps(changed, filtered)


def test_cycle_reports_the_dependency_path() -> None:
    @transform(id="loop", rows=readings)
    def loop(rows: Input[Readings]) -> pl.LazyFrame:
        return rows.frame

    # Model an invalid graph without changing a shared decoration.
    object.__setattr__(loop, "parents", {"rows": loop})
    with pytest.raises(ValueError, match="loop -> loop"):
        infer_steps(loop)


def test_generation_rejects_unsafe_or_ambiguous_names() -> None:
    with pytest.raises(ValueError, match="Invalid Python name"):
        generate_types({"bad": pl.Schema({"class": pl.String})})
    with pytest.raises(ValueError, match="Duplicate or reserved"):
        generate_types({"decimal": readings.schema})
    with pytest.raises(ValueError, match="Rename reserved column"):
        generate_datasets({"samples.json": reserved()})


def test_two_inputs_join_without_colliding_column_names() -> None:
    baseline = Source("raw.baseline", 1, Readings())

    @transform(id="join_readings", current=filtered, previous=baseline)
    def join_readings(current: Input[Filtered], previous: Input[Readings]) -> pl.LazyFrame:
        return current.frame.join(
            previous.frame.rename({"amount": "prior_amount"}), on=list(key), how="left", validate="m:1"
        )

    draft = Pipeline(id="joined", outputs=[Output(id="changes", source=join_readings, key=key)])
    plan = draft.plan()
    assert plan.dependencies["join_readings"] == {"current": "filtered", "previous": "raw.baseline"}
    assert plan.steps["join_readings"].names() == ["meter", "sequence", "amount", "prior_amount"]
    contract = plan.propose("changes", version=1, nullable=("prior_amount",))
    candidate = Pipeline(id="joined", outputs=[Output.pinned(source=join_readings, contract=contract)])
    result = candidate.validate({readings.id: sample(), baseline.id: sample().head(1)})["changes"]
    assert result.sort(["meter", "sequence"])["prior_amount"].to_list() == [1, None, None]


def test_output_pins_are_checked_during_planning() -> None:
    @transform(id="removed", rows=readings)
    def removed(rows: Input[Readings]) -> pl.LazyFrame:
        return rows.frame.drop("amount")

    candidate = Pipeline(id="measurements", outputs=[Output.pinned(source=removed, contract=proposal())])
    with pytest.raises(ValueError, match="Missing.*amount"):
        candidate.plan()


def test_multiple_reviewed_outputs_and_stable_declarations() -> None:
    raw_pin = Contract.propose(id="original", version=1, schema=readings.schema, key=key, nullable=("amount",))
    outputs = [*pinned().outputs, Output.pinned(source=filtered, contract=raw_pin)]
    pipeline = Pipeline(id="measurements", outputs=outputs)
    outputs.clear()
    result = pipeline.validate({readings.id: sample()})
    assert result["original"].equals(sample())
    assert result["samples"]["amount"].to_list() == [2, 4, 6]


def test_preview_limits_the_result_after_aggregation_and_ignores_other_steps() -> None:
    from industrialize.ontology.pipelines import preview

    @transform(id="totals", data=filtered)
    def totals(data: Input[Filtered]) -> pl.LazyFrame:
        return data.frame.select(total=data.cols.amount.expr.sum())

    fixtures = {readings.id: sample()}
    assert preview(totals, fixtures, limit=1).item() == 6
    with pytest.raises(ValueError, match="limit"):
        preview(totals, fixtures, limit=26)
    with pytest.raises(ValueError, match="duplicate key"):
        pinned().candidate({readings.id: pl.concat([sample(), sample().head(1)])}, limit=1)


def test_candidate_uses_output_samples_from_the_same_run() -> None:
    result = pinned().candidate({readings.id: sample()}, limit=1)
    assert result.samples["scaled"].rows.equals(result.outputs["samples"].head(1))
    assert result.samples["raw.readings"].total == result.samples["filtered"].total == 3
