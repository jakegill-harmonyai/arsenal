'''Mapping and publication guarantees for the standalone runner.'''

import sqlite3
from contextlib import closing
from pathlib import Path

import pyarrow as pa
import pytest

from examples.seed import seed
from ontology.model import Binding, PipelineDefinition
from ontology.runner import Runner

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def runner(tmp_path, runtime_inventory):
    r = Runner(tmp_path, runtimes=runtime_inventory)
    seed(r)
    return r


@pytest.fixture
def pipeline():
    return PipelineDefinition.load(EXAMPLES / "inspections.yaml")


@pytest.fixture
def fleet():
    return Binding.load(EXAMPLES / "fleet.yaml")


def rows(runner, run):
    return runner.read(run).sort_by("site").to_pylist()


def test_same_product_two_installations(runner, fleet, pipeline, tmp_path):
    '''The same measures distinguish zero open work from unavailable order data.'''
    report = runner.run(pipeline, fleet)
    assert rows(runner, report) == [
        {"site": "North", "failed_inspections": 1, "failed_checks": 2, "checks_with_open_work": 1},
        {"site": "South", "failed_inspections": 1, "failed_checks": 1, "checks_with_open_work": 0},
    ]
    mill_runner = Runner(tmp_path / "mill", runtimes=runner.runtimes)
    seed(mill_runner, "manufacturer")
    mill = mill_runner.run(pipeline, Binding.load(EXAMPLES / "manufacturer.yaml"))
    assert rows(mill_runner, mill) == [
        {"site": "Mill", "failed_inspections": 1, "failed_checks": 1, "checks_with_open_work": None}
    ]
    assert runner.current(pipeline.identifier).id == report.id
    assert mill_runner.current(pipeline.identifier).id == mill.id


def test_replay_after_order_closure_uses_original_inputs_and_never_promotes(runner, pipeline, fleet, tmp_path):
    '''A replay after restart must still see the original open orders.'''
    original = runner.run(pipeline, fleet)
    orders = runner.catalog.load_table("raw.work_orders")
    before = orders.scan().to_arrow()
    orders.overwrite(before.set_column(2, "is_open", pa.array([False] * 3)))
    updated = runner.run(pipeline, fleet)
    assert rows(runner, updated)[0]["checks_with_open_work"] == 0
    reopened = Runner(tmp_path, runtimes=runner.runtimes)
    again = reopened.replay(original.id)
    assert again.inputs == original.inputs
    assert rows(reopened, again) == rows(runner, original)
    assert reopened.current(pipeline.identifier).id == updated.id


@pytest.mark.parametrize("fault", ["gap", "overlap", "orphan", "duplicate", "null"])
def test_invalid_refresh_preserves_published_output(runner, pipeline, fleet, fault):
    '''Bad assignments, references or keys leave the previous report available.'''
    good = runner.run(pipeline, fleet)
    depots = runner.catalog.load_table("raw.depots")
    assignments = depots.scan().to_arrow()
    checks = runner.catalog.load_table("raw.checks")
    data = checks.scan().to_arrow()
    if fault == "gap":
        depots.overwrite(assignments.slice(1))
        error = "no match"
    elif fault == "overlap":
        depots.append(assignments.slice(0, 1))
        error = "ambiguous"
    elif fault == "orphan":
        checks.overwrite(data.set_column(1, "inspection_id", pa.array(["x", "a", "b"])))
        error = "missing parent"
    elif fault == "duplicate":
        checks.append(data.slice(0, 1))
        error = "duplicate key"
    else:
        checks.overwrite(data.set_column(2, "passed", pa.array([None, False, True])))
        error = "null in required"
    with pytest.raises(ValueError, match=error):
        runner.run(pipeline, fleet)
    assert runner.history()[0]["status"] == "failed"
    assert runner.current(pipeline.identifier).id == good.id


def test_replay_rejects_replaced_input(runner, pipeline, fleet):
    '''Reusing a table name cannot restore its original identity.'''
    good = runner.run(pipeline, fleet)
    data = runner.catalog.load_table("raw.checks").scan().to_arrow()
    runner.catalog.drop_table("raw.checks")
    runner.catalog.create_table("raw.checks", schema=data.schema).append(data)
    with pytest.raises(ValueError, match="replaced"):
        runner.replay(good.id)
    assert runner.current(pipeline.identifier).id == good.id


def test_missing_snapshot_never_resolves_to_latest(runner, pipeline, fleet):
    '''An expired snapshot prevents replay even when a newer version exists.'''
    original = runner.run(pipeline, fleet)
    orders = runner.catalog.load_table("raw.work_orders")
    orders.append(pa.table({"id": ["4"], "check_id": ["c3"], "is_open": [True]}))
    orders.maintenance.expire_snapshots().by_id(original.inputs["raw.work_orders"].snapshot_id).commit()
    with pytest.raises(ValueError, match="no longer available"):
        runner.replay(original.id)


def test_pipeline_definition_and_types_checked(runner, pipeline, fleet):
    '''Bindings must name valid identifiers and supply every field with its declared type.'''
    fleet.sources["checks"].columns["passed"] = "id"
    with pytest.raises(ValueError, match="expected boolean"):
        runner.run(pipeline, fleet)
    fleet.sources["checks"].columns.pop("passed")
    with pytest.raises(ValueError, match="exactly once"):
        runner.run(pipeline, fleet)
    with pytest.raises(ValueError, match="string_pattern_mismatch"):
        Binding.model_validate(
            {
                "pipeline": "a@1",
                "sources": {"checks": {"table": "raw.checks; DROP TABLE raw.checks", "columns": {"id": "id"}}},
            }
        )


def test_unsupported_runtime_does_not_fall_back(runner, pipeline, fleet):
    '''Incompatible runtimes fail before the runner records an attempt.'''
    with pytest.raises(ValueError, match="unavailable"):
        runner.run(pipeline, fleet, runtime="unregistered")
    pipeline.engines = [engine for engine in pipeline.engines if engine != runner.runtimes.installed[runner.runtimes.selection()].engine]
    with pytest.raises(ValueError, match="unavailable"):
        runner.run(pipeline, fleet)
    assert runner.history() == []


def test_incompatible_output_is_never_visible(runner, fleet, pipeline):
    '''A stored result with the wrong field type cannot become current.'''
    good = runner.run(pipeline, fleet)
    pipeline.output.fields["site"] = "boolean"
    with pytest.raises(ValueError, match="output schema mismatch"):
        runner.run(pipeline, fleet)
    assert runner.current(pipeline.identifier).id == good.id


def test_unrelated_operation_exact_lookup_and_composite_key(runner):
    '''Location history uses a composite key and an exact lookup without inspection logic.'''
    pipeline = PipelineDefinition.model_validate(
        {
            "name": "locations",
            "version": 1,
            "engines": [runner.runtimes.installed[runner.runtimes.selection()].engine],
            "inputs": {
                "locations": {
                    "key": ["region", "unit", "since"],
                    "fields": {"region": "string", "unit": "string", "since": "instant", "title": "string"},
                }
            },
            "query": "SELECT region, unit, since, title FROM locations",
            "output": {
                "key": ["region", "unit", "since"],
                "fields": {"region": "string", "unit": "string", "since": "instant", "title": "string"},
            },
        }
    )
    titles = pa.table({"code": ["North", "South", "East"], "label": ["N", "S", "E"]})
    runner.catalog.create_table("raw.titles", schema=titles.schema).append(titles)
    binding = Binding.model_validate(
        {
            "pipeline": "locations@1",
            "sources": {
                "locations": {
                    "table": "raw.depots",
                    "columns": {"region": "fleet_id", "unit": "vehicle", "since": "assigned_at"},
                    "lookups": [
                        {"table": "raw.titles", "match": {"depot": "code"}, "columns": {"title": "label"}}
                    ],
                },
            },
        }
    )
    result = runner.read(runner.run(pipeline, binding))
    assert sorted(result.column("title").to_pylist()) == ["E", "N", "S"]


def test_output_key_must_be_unique_before_publication(runner, pipeline, fleet):
    '''Even a valid input can produce duplicate output keys.'''
    pipeline.query = " UNION ALL ".join([f"SELECT * FROM ({pipeline.query}) t"] * 2)
    with pytest.raises(ValueError, match="duplicate key"):
        runner.run(pipeline, fleet)
    with pytest.raises(ValueError, match="no published output"):
        runner.current(pipeline.identifier)


def test_failed_runtime_connection_is_recorded(runner, pipeline, fleet, monkeypatch):
    def unavailable(*args):
        raise ValueError("runtime offline")

    monkeypatch.setattr("ontology.execution.connect", unavailable)
    with pytest.raises(ValueError, match="runtime offline"):
        runner.run(pipeline, fleet)
    assert runner.history()[0]["status"] == "failed"


@pytest.mark.parametrize("mixed", [False, True])
def test_upgrade_local_runs(runner, fleet, pipeline, tmp_path, mixed):
    first = runner.run(pipeline, fleet)
    with closing(sqlite3.connect(runner.location)) as db, db:
        db.execute("ALTER TABLE runs ADD COLUMN customer TEXT DEFAULT 'fleet'")
        db.execute("UPDATE runs SET manifest=json_set(manifest, '$.binding.customer', customer)")
        if mixed:
            db.execute("UPDATE runs SET customer='other'")
    if mixed:
        with pytest.raises(ValueError, match="independent homes"):
            Runner(tmp_path)
        with closing(sqlite3.connect(runner.location)) as db:
            assert db.execute("SELECT customer FROM runs").fetchone() == ("other",)
    else:
        assert Runner(tmp_path).current(pipeline.identifier) == first
        assert Runner(tmp_path).get(first.id) == first
