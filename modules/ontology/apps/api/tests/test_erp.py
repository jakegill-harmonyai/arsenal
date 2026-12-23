"""Exercise the factory seed through the same Iceberg runner as the service."""

from pathlib import Path

import pyarrow as pa
import pytest

from examples.erp.seed import MOVE, ORIGINAL_COLUMNS, datasets, seed
from ontology.iceberg import pin, projection
from ontology.model import Binding, PipelineDefinition
from ontology.runner import Runner

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_factory(tmp_path):
    runner = Runner(tmp_path)
    seed(runner)
    catalog = runner.catalog
    data = datasets()
    snapshots = {name: catalog.load_table(f"raw.{name}").current_snapshot().snapshot_id for name in data}
    seed(runner)
    for name, rows in data.items():
        table = catalog.load_table(f"raw.{name}")
        assert table.current_snapshot().snapshot_id == snapshots[name]
        assert table.scan().to_arrow().num_rows == len(rows)
        assert len(table.schema().fields) >= 20

    def run(definition_file, binding):
        pipeline = PipelineDefinition.load(EXAMPLES / f"{definition_file}.yaml")
        source = Binding.load(EXAMPLES / "erp" / f"{binding}.yaml")
        publication = runner.run(pipeline, source)
        selected = projection(catalog, pipeline, source, publication.inputs)
        for table, columns in selected.items():
            assert set(columns) < set(data[table.removeprefix("raw.")][0])
        if binding == "quality":
            assert selected == {
                "raw.erp_inspections": ["cell_no", "division", "inspected_at", "inspection_no"],
                "raw.erp_cells": ["cell_no", "division", "plant", "valid_from", "valid_to"],
                "raw.erp_results": ["in_spec", "inspection_no", "reading_no"],
                "raw.erp_work_orders": ["outstanding", "reading_no", "work_order"],
            }
        return runner.read(publication).to_pylist()

    plan = run("production_plan", "production")
    orders = data["erp_production_orders"]
    assert len(plan) == len(orders) == 240
    assert {row["order_id"]: row["planned_units"] for row in plan} == {row["order_no"]: row["units"] for row in orders}

    lots = {row["ref"] for row in run("subjects", "lots")}
    assert len(lots) == 240
    observations = run("observations", "observations")
    assert len(observations) == 480
    assert {row["subject_ref"] for row in observations} == lots

    gauges = {row["ref"] for row in run("gauges", "gauges")}
    assert len(gauges) == 12
    pairs = run("lot_gauges", "lot_gauges")
    inspected = {row["inspection_no"]: row["lot_no"] for row in data["erp_inspections"]}
    expected = {(inspected[r["inspection_no"]], r["gauge_id"]) for r in data["erp_results"]}
    assert len(pairs) == len(expected) == 720
    assert {(p["lot_ref"], p["gauge_ref"]) for p in pairs} == expected
    assert {p["gauge_ref"] for p in pairs} == gauges

    report = {row["site"]: row for row in run("inspections", "quality")}
    assert set(report) == {"Cleveland", "Dayton", "Toledo"}
    assert sum(r["failed_inspections"] for r in report.values()) == 112
    assert sum(r["failed_checks"] for r in report.values()) == 121
    assert sum(r["checks_with_open_work"] for r in report.values()) == 92
    open_work = {w["reading_no"] for w in data["erp_work_orders"] if w["outstanding"]}
    for site, row in report.items():

        def plant(i):
            if i["division"] == "Assembly":
                return "Dayton"
            return "Toledo" if i["cell_no"] == "C01" and i["inspected_at"] >= MOVE else "Cleveland"

        ids = {i["inspection_no"] for i in data["erp_inspections"] if plant(i) == site}
        failed = [r for r in data["erp_results"] if r["inspection_no"] in ids and not r["in_spec"]]
        assert row["failed_inspections"] == len({r["inspection_no"] for r in failed})
        assert row["failed_checks"] == len(failed)
        assert row["checks_with_open_work"] == sum(r["reading_no"] in open_work for r in failed)


def test_erp_traceability():
    data = datasets()
    orders = {row["order_no"]: row for row in data["erp_production_orders"]}
    lots = {row["lot_no"]: row for row in data["erp_lots"]}
    inspections = {row["inspection_no"]: row for row in data["erp_inspections"]}
    results = {row["reading_no"]: row for row in data["erp_results"]}
    for reading in results.values():
        inspection = inspections[reading["inspection_no"]]
        lot = lots[inspection["lot_no"]]
        order = orders[lot["order_no"]]
        assert inspection["order_no"] == order["order_no"]
        assert inspection["item_no"] == lot["item_no"] == order["item_no"]
        assert lot["created_at"] <= inspection["started_at"] <= reading["measured_at"] <= inspection["inspected_at"]
        assert reading["in_spec"] == (reading["defect_code"] is None)
    for work in data["erp_work_orders"]:
        reading = results[work["reading_no"]]
        assert not reading["in_spec"]
        assert work["nonconformance_no"] == reading["nonconformance_no"]
        assert work["outstanding"] == (work["closed_at"] is None)
        assert work["outstanding"] == (work["status_code"] == "OPEN")


def _original_factory(runner, *, edited=False):
    catalog = runner.catalog
    catalog.create_namespace("raw")
    for name, rows in datasets().items():
        if edited and name == "erp_work_orders":
            rows[0]["task"] = "Investigate"
        records = pa.Table.from_pylist(rows).select(ORIGINAL_COLUMNS[name])
        table = catalog.create_table(f"raw.{name}", schema=records.schema)
        table.append(records)
    return {name: pin(catalog, f"raw.{name}") for name in ORIGINAL_COLUMNS}


def test_widen_preserves_history(tmp_path):
    runner = Runner(tmp_path)
    original = _original_factory(runner)
    pipeline = PipelineDefinition.load(EXAMPLES / "inspections.yaml")
    binding = Binding.load(EXAMPLES / "erp/quality.yaml")
    before = runner.run(pipeline, binding)
    seed(runner)
    assert all(pin(runner.catalog, ref.table) == ref for ref in original.values())

    seed(runner, widen_existing=True)
    upgraded = {name: pin(runner.catalog, ref.table) for name, ref in original.items()}
    for name, rows in datasets().items():
        table = runner.catalog.load_table(original[name].table)
        assert upgraded[name].uuid == original[name].uuid
        assert table.scan().to_arrow().to_pylist() == rows
        previous = table.scan(snapshot_id=original[name].snapshot_id, selected_fields=tuple(ORIGINAL_COLUMNS[name]))
        assert previous.to_arrow().equals(pa.Table.from_pylist(rows).select(ORIGINAL_COLUMNS[name]))

    expected = runner.read(before).sort_by("site")
    assert runner.read(runner.replay(before.id)).sort_by("site").equals(expected)
    assert runner.read(runner.run(pipeline, binding)).sort_by("site").equals(expected)
    seed(runner, widen_existing=True)
    assert all(pin(runner.catalog, ref.table) == ref for ref in upgraded.values())


def test_widen_rejects_edited_example_before_changing_any_table(tmp_path):
    runner = Runner(tmp_path)
    original = _original_factory(runner, edited=True)
    with pytest.raises(ValueError, match="raw.erp_work_orders"):
        seed(runner, widen_existing=True)
    assert all(pin(runner.catalog, ref.table) == ref for ref in original.values())
