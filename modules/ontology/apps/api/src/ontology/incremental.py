"""Reuse validated partitions only when their complete dependencies are known."""

from dataclasses import dataclass

from .engines import Engine
from .model import Convert, ConvertUnit, Filter, Group, Join, Operation, Project, QueryPlan, Run, Snapshot
from .relational import render


@dataclass(frozen=True)
class PriorResult:
    run_id: int
    inputs: dict[str, Snapshot]
    output: Snapshot
    engine_version: str | None


def difference(left: str, right: str, fields: str = "*") -> str:
    """Bag comparison preserves repeated rows that can affect a count."""
    return f"SELECT {fields} FROM {left} EXCEPT ALL SELECT {fields} FROM {right}"


def _requires_full_run(step: Operation) -> bool:
    """Partial recomputation covers terminal counts, required joins and unrenamed columns only."""
    if isinstance(step, Group):
        return bool(step.aggregates) or step.count is None
    return (isinstance(step, Join) and step.kind == "left") or (isinstance(step, Project) and bool(step.source))


def eligible(run: Run) -> bool:
    plan = run.pipeline.query
    if not isinstance(plan, QueryPlan) or plan.output != plan.steps[-1].id:
        return False
    if any(_requires_full_run(step) for step in plan.steps):
        return False
    keys = run.pipeline.output.key
    if isinstance(plan.steps[-1], Group):
        return keys == plan.steps[-1].by and not any(isinstance(step, Group) for step in plan.steps[:-1])
    source = plan.steps[0].input
    if source not in run.pipeline.inputs or run.pipeline.inputs[source].key != keys:
        return False
    # A row-local chain must preserve every component of the input key.
    for step in plan.steps:
        if step.input != source or not isinstance(step, (Filter, Project, Convert, ConvertUnit)):
            return False
        if isinstance(step, Project) and not set(keys).issubset(step.fields):
            return False
        if isinstance(step, (Convert, ConvertUnit)) and step.field in keys:
            return False
        source = step.id
    return True


def recompute(engine: Engine, run: Run, prior: PriorResult, old_inputs: dict[str, str]) -> int:
    """Find changes after effective lookups, then recompute entire affected output keys."""
    plan = run.pipeline.query
    inputs = run.pipeline.inputs
    last = plan.steps[-1]
    q = engine.dialect.quote
    keys = run.pipeline.output.key
    key_sql = ", ".join(map(q, keys))
    fields = list(run.pipeline.output.fields)
    result_sql = ", ".join(map(q, fields))
    engine.scan("_previous", prior.output, fields)
    if isinstance(last, Group):
        if len(plan.steps) == 1:
            old, new = q(old_inputs[last.input]), q(last.input)
        else:
            prefix = plan.model_copy(update={"steps": plan.steps[:-1], "output": last.input})
            engine.view("_old_rows", render(prefix, inputs, engine.dialect, aliases=old_inputs))
            engine.view("_new_rows", render(prefix, inputs, engine.dialect))
            old, new = "_old_rows", "_new_rows"
    else:
        primary = plan.steps[0].input
        old, new = q(old_inputs[primary]), q(primary)

    engine.view("_removed", difference(old, new))
    engine.view("_added", difference(new, old))
    engine.view("_affected", f"SELECT {key_sql} FROM _removed UNION SELECT {key_sql} FROM _added")
    invalid = " OR ".join(f"{q(key)} IS NULL" for key in keys)
    if engine.first(f"SELECT 1 FROM _affected WHERE {invalid} LIMIT 1"):
        raise ValueError("Null output key in changed rows")
    count = engine.first("SELECT count(*) FROM _affected")[0]
    if not count:
        engine.view("_result", f"SELECT {result_sql} FROM _previous")
        return 0

    match = " AND ".join(f"a.{q(key)} = v.{q(key)}" for key in keys)
    touched = f"EXISTS (SELECT 1 FROM _affected a WHERE {match})"
    engine.view("_changed", f"SELECT * FROM {new} v WHERE {touched}")
    if isinstance(last, Group):
        sql = f"SELECT {key_sql}, count(*) AS {q(last.count)} FROM _changed GROUP BY {key_sql}"
    else:
        sql = render(plan, inputs, engine.dialect, aliases={primary: "_changed"})
    engine.view("_replacement", sql)
    engine.view("_result", f"SELECT {result_sql} FROM _previous v WHERE NOT {touched} UNION ALL SELECT {result_sql} FROM _replacement")
    return count
