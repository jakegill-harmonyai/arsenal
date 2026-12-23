"""Compare identical input snapshots under two independently supplied runtime profiles."""

from pathlib import Path

import pytest

from examples.seed import seed
from ontology.model import Binding, PipelineDefinition
from ontology.runner import Runner


@pytest.mark.parametrize("example", ["manufacturer", "fleet"])
def test_runtime_replay_preserves_rows_and_current_publication(example, replay_profiles):
    examples = Path(__file__).resolve().parents[1] / "examples"
    inventory, target, home, catalog, preseeded = replay_profiles
    runner = Runner(home, catalog, inventory)
    if not preseeded:
        seed(runner, example)
    pipeline = PipelineDefinition.load(examples / "inspections.yaml")
    first = runner.run(pipeline, Binding.load(examples / f"{example}.yaml"))
    second = runner.replay(first.id, runtime=target)
    assert first.runtime == inventory.selection()
    assert second.runtime == target
    assert second.engine == inventory.installed[target].engine
    assert first.inputs == second.inputs
    assert runner.read(first).sort_by("site").to_pylist() == runner.read(second).sort_by("site").to_pylist()
    assert runner.current(pipeline.identifier).id == first.id


def test_runtime_replay_managed_operations(replay_profiles):
    """Run a managed graph through both profiles without embedding SQL in the definition."""
    from src.schemas.ontology.pipeline import PipelineSpec
    from src.services.ontology.pipeline.compiler import compile_spec

    runner = Runner(replay_profiles.home, replay_profiles.catalog, replay_profiles.inventory)
    if not replay_profiles.preseeded:
        seed(runner)
    spec = PipelineSpec.model_validate(
        {
            "name": "work_by_inspection",
            "inputs": {
                "checks": {"key": ["id"], "fields": {"id": "string", "inspection_id": "string"}},
                "orders": {"key": ["id"], "fields": {"id": "string", "check_id": "string"}},
            },
            "steps": [
                {
                    "operation": "join",
                    "input": "orders",
                    "right": "checks",
                    "id": "linked",
                    "match": {"check_id": "id"},
                    "columns": {"inspection": "inspection_id"},
                },
                {"operation": "convert", "input": "linked", "id": "clean", "field": "inspection", "target": "string", "trim": True},
                {"operation": "filter", "input": "clean", "id": "included", "field": "inspection", "comparison": "ne", "value": "O'Brien"},
                {"operation": "project", "input": "included", "id": "selected", "fields": ["inspection", "id"], "distinct": True},
                {"operation": "group", "input": "selected", "id": "totals", "by": ["inspection"], "count": "order_count"},
            ],
            "output": {"step": "totals", "key": ["inspection"]},
        }
    )
    definition, _ = compile_spec(spec, 1)
    assert isinstance(definition.model_dump()["query"], dict)
    assert "engines" not in definition.model_dump()
    binding = Binding(
        pipeline=definition.identifier,
        sources={
            "orders": {"table": "raw.work_orders", "columns": {"id": "id", "check_id": "check_id"}},
            "checks": {"table": "raw.checks", "columns": {"id": "id", "inspection_id": "inspection_id"}},
        },
    )
    first = runner.run(definition, binding)
    second = runner.replay(first.id, runtime=replay_profiles.target)
    assert first.inputs == second.inputs
    assert first.pipeline == second.pipeline == definition
    assert runner.read(first).to_pylist() == runner.read(second).to_pylist() == [{"inspection": "a", "order_count": 3}]
    assert runner.current(definition.identifier).id == first.id


def test_deployment_selection_rules(runtime_inventory):
    from ontology.model import Runtimes

    profiles = runtime_inventory.installed
    second = runtime_inventory.default
    first = next(iter(profiles.keys() - {second}))
    assert Runtimes(installed={first: profiles[first]}).selection() == first
    with pytest.raises(ValueError, match="configure an installation default"):
        Runtimes(installed=profiles).selection()
    with pytest.raises(ValueError, match="not installed"):
        Runtimes(installed=profiles, default="missing")
    assert runtime_inventory.selection(first) == first
    assert runtime_inventory.selection() == second
