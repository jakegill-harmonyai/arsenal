"""Typed versions must reproduce the installed SQL they replace, including absent inputs."""

from pathlib import Path

import pyarrow as pa
import pytest
from pydantic import ValidationError

from examples.erp.seed import seed as seed_factory
from examples.seed import seed
from ontology.incremental import eligible
from ontology.model import Binding, Input, PipelineDefinition, QueryPlan, Run
from ontology.relational import DISTRIBUTED_SQL, LOCAL_SQL, render
from ontology.runner import Runner
from src.schemas.ontology.pipeline import PipelineSpec
from src.services.ontology.pipeline.compiler import analyze, compile_spec, installed_spec, refuse_invalid_plan

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
FACTORY = {
    "failures_by_site": ("inspections", "quality"),
    "subjects": ("subjects", "lots"),
    "observations": ("observations", "observations"),
    "production_plan": ("production_plan", "production"),
    "gauges": ("gauges", "gauges"),
    "lot_gauges": ("lot_gauges", "lot_gauges"),
}


def typed(name):
    return PipelineDefinition.load(EXAMPLES / "typed" / f"{name}.yaml")


def compare(runner, sql, plan, binding):
    """Return sorted rows only after both versions agree on schema and content."""
    results = []
    for definition in (sql, plan):
        run = runner.run(definition, binding.model_copy(update={"pipeline": definition.identifier}))
        table = runner.read(run)
        assert set(table.column_names) == set(definition.output.fields)
        results.append(table.select(sorted(table.column_names)).sort_by([(key, "ascending") for key in definition.output.key]))
    assert results[0].schema.equals(results[1].schema) and results[0].to_pylist() == results[1].to_pylist()
    return results[1].to_pylist()


@pytest.fixture(scope="module")
def factory(tmp_path_factory):
    runner = Runner(tmp_path_factory.mktemp("factory"))
    seed_factory(runner)
    return runner


@pytest.mark.parametrize("name", FACTORY)
def test_factory_matches_installed_sql(factory, name):
    installed, binding = FACTORY[name]
    sql, plan = PipelineDefinition.load(EXAMPLES / f"{installed}.yaml"), typed(name)
    refuse_invalid_plan(plan)
    assert (plan.inputs, plan.output, plan.measures, plan.interface, plan.relationships) == (
        sql.inputs,
        sql.output,
        sql.measures,
        sql.interface,
        sql.relationships,
    )
    rows = compare(factory, sql, plan, Binding.load(EXAMPLES / "erp" / f"{binding}.yaml"))
    if name == "failures_by_site":
        totals = [sum(row[k] for row in rows) for k in ("failed_inspections", "failed_checks", "checks_with_open_work")]
        assert totals == [112, 121, 92]


@pytest.mark.parametrize("example", ["fleet", "manufacturer"])
def test_open_work_is_unknown_without_orders(tmp_path, example):
    runner = Runner(tmp_path)
    seed(runner, example)
    sql, plan = PipelineDefinition.load(EXAMPLES / "inspections.yaml"), typed("failures_by_site")
    binding = Binding.load(EXAMPLES / f"{example}.yaml")
    rows = compare(runner, sql, plan, binding)
    if example == "manufacturer":
        assert rows == [{"site": "Mill", "failed_inspections": 1, "failed_checks": 1, "checks_with_open_work": None}]
        return
    assert [row["checks_with_open_work"] for row in rows] == [1, 0]
    binding.sources.pop("orders")
    assert [row["checks_with_open_work"] for row in compare(runner, sql, plan, binding)] == [None, None]
    # A site without a single failure still reports zero.
    checks = runner.catalog.load_table("raw.checks")
    before = checks.scan().to_arrow()
    checks.overwrite(before.set_column(before.column_names.index("passed"), "passed", pa.array([True] * 3)))
    rows = compare(runner, sql, plan, Binding.load(EXAMPLES / "fleet.yaml"))
    assert [(r["failed_inspections"], r["failed_checks"], r["checks_with_open_work"]) for r in rows] == [(0, 0, 0)] * 2


ORDERS = {"fields": {"order_id": "string", "check_id": "string", "hours": "int"}, "key": ["order_id"]}
CHECKS = {"fields": {"check_id": "string", "site": "string"}, "key": ["check_id"]}
PER_CHECK = {"id": "per_check", "operation": "group", "input": "orders", "by": ["check_id"], "aggregates": {"hours": {"op": "sum", "field": "hours"}}}
ADD_HOURS = {
    "id": "add_hours",
    "operation": "join",
    "kind": "left",
    "input": "checks",
    "right": "per_check",
    "match": {"check_id": "check_id"},
    "columns": {"hours": "hours"},
}
TOTAL = {"id": "total", "operation": "group", "input": "add_hours", "by": ["site"], "aggregates": {"hours": {"op": "sum", "field": "hours"}}}


def spec(*steps, orders=ORDERS, key=("site",)):
    body = {"name": "hours", "inputs": {"checks": CHECKS, "orders": orders}, "steps": list(steps)}
    return PipelineSpec.model_validate(body | {"output": {"step": steps[-1]["id"], "key": list(key)}})


def test_step_metadata_follows_the_values():
    compiled = analyze(spec(PER_CHECK, ADD_HOURS, TOTAL), 1)
    assert compiled.lineage == {"site": ["checks.site"], "hours": ["orders.hours"]}
    joined = compiled.steps["add_hours"]
    assert (joined.key, joined.nullable, joined.fields["hours"]) == (["check_id"], {"hours"}, "int")
    report = analyze(installed_spec(typed("failures_by_site")), 2)
    # The orders decide only the open work measure, even though both share a join.
    assert not any(source.startswith("orders.") for source in report.lineage["failed_checks"])
    assert report.lineage["checks_with_open_work"] == ["orders.result_id"]


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([ADD_HOURS | {"right": "orders"}, TOTAL], "complete right key"),
        ([PER_CHECK, ADD_HOURS | {"right": "missing"}, TOTAL], "unknown right input"),
        ([PER_CHECK, ADD_HOURS | {"columns": {"site": "hours"}}, TOTAL], "duplicate or missing field"),
        ([PER_CHECK, ADD_HOURS, TOTAL | {"aggregates": {"hours": {"op": "sum", "field": "site"}}}], "integer column"),
        ([PER_CHECK, ADD_HOURS, TOTAL | {"aggregates": {"hours": {"op": "count", "field": "nope"}}}], "unknown column"),
        ([PER_CHECK, ADD_HOURS, TOTAL | {"aggregates": {"site": {"op": "count", "field": "hours"}}}], "count alias"),
        ([PER_CHECK, ADD_HOURS | {"kind": "inner"}, TOTAL], "or use a left join"),
    ],
)
def test_unsafe_steps_are_refused(steps, message):
    with pytest.raises(ValueError, match=message):
        compile_spec(spec(*steps), 1)


def test_a_join_cannot_repeat_rows():
    merged = {"id": "trimmed", "operation": "convert", "input": "per_check", "field": "check_id", "target": "string", "trim": True}
    with pytest.raises(ValueError, match="no unique key"):
        compile_spec(spec(PER_CHECK, merged, ADD_HOURS | {"right": "trimmed"}, TOTAL), 1)


def test_missing_optional_input_must_be_acknowledged():
    optional = ORDERS | {"optional": True}
    with pytest.raises(ValueError, match=r"requires: expected \['orders'\]"):
        compile_spec(spec(PER_CHECK, ADD_HOURS, TOTAL, orders=optional), 1)
    rule = {"op": "sum", "field": "hours", "requires": ["orders"]}
    steps = [PER_CHECK | {"aggregates": {"hours": rule}}, ADD_HOURS, TOTAL | {"aggregates": {"hours": rule}}]
    definition, _ = compile_spec(spec(*steps, orders=optional), 1)
    assert definition.output.nullable == ["hours"]
    with pytest.raises(ValueError, match=r"requires: expected \[\]"):
        compile_spec(spec(*steps), 1)


def test_group_needs_a_measure():
    with pytest.raises(ValidationError, match="count or an aggregate"):
        spec({"id": "sites", "operation": "group", "input": "checks", "by": ["site"]})


def test_installed_plan_must_match_its_declaration():
    plan = typed("failures_by_site")
    output = plan.output.model_copy(update={"nullable": []})
    with pytest.raises(ValueError, match="not the declared output"):
        refuse_invalid_plan(plan.model_copy(update={"output": output}))
    pairs = typed("lot_gauges")
    pairs.inputs["readings"].references.clear()
    with pytest.raises(ValueError, match="declare the references"):
        refuse_invalid_plan(pairs)


def test_existing_plans_keep_their_serialized_form():
    """Stored fingerprints cover this exact JSON. New defaults must stay out of it."""
    steps = [
        {"id": "kept", "input": "a", "operation": "filter", "field": "x", "comparison": "eq", "value": "1"},
        {"id": "joined", "input": "a", "operation": "join", "right": "b", "match": {"x": "x"}, "columns": {"y": "y"}},
        {"id": "picked", "input": "joined", "operation": "project", "fields": ["x"], "distinct": False},
        {"id": "counted", "input": "picked", "operation": "group", "by": ["x"], "count": "n"},
    ]
    plan = QueryPlan(steps=steps, output="counted")
    assert plan.model_dump(mode="json") == {"steps": steps, "output": "counted"}


def test_new_steps_always_recompute_in_full():
    plan = typed("failures_by_site")
    binding = Binding.load(EXAMPLES / "erp/quality.yaml").model_copy(update={"pipeline": plan.identifier})
    run = Run(id="r", pipeline=plan, binding=binding, runtime="local", engine="duckdb", engine_version="1", catalog="local", inputs={})
    assert not eligible(run)
    assert not eligible(run.model_copy(update={"pipeline": typed("gauges")}))
    assert eligible(run.model_copy(update={"pipeline": typed("production_plan")}))


def test_spark_rendering_uses_the_same_rules():
    plan = typed("failures_by_site")
    spark, local = (render(plan.query, plan.inputs, dialect) for dialect in (DISTRIBUTED_SQL, LOCAL_SQL))
    assert spark.count("LEFT JOIN") == 2 and "(SELECT `orders` FROM availability)" in spark
    assert "CAST(coalesce(sum(`failed`), 0) AS BIGINT) AS `failed_checks`" in spark
    assert spark.replace("`", '"') == local


def test_one_step_can_be_rendered_alone():
    plan = QueryPlan(steps=[{"id": "ids", "input": "orders", "operation": "project", "fields": ["x"], "source": {"x": "id"}}], output="ids")
    sql = render(plan, {"orders": Input(fields={"id": "string"}, key=["id"])}, LOCAL_SQL, step="ids")
    assert sql == 'WITH "_op_0" AS (SELECT "id" AS "x" FROM "orders") SELECT * FROM "_op_0"'
