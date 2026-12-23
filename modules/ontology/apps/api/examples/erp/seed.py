"""Seed a fictional precision parts manufacturer and optionally publish its initial mappings."""

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import uuid4

import pyarrow as pa
import yaml

from examples.demo import request
from ontology.runner import Runner

HERE = Path(__file__).parent
START = datetime(2026, 1, 1, 8, tzinfo=UTC)
MOVE = START + timedelta(days=31)


# Each assignment uses an inclusive start and an exclusive end.
def _cell_assignment(division, cell, plant, start, end=None):
    plant_code = {"Cleveland": "OH01", "Dayton": "OH02", "Toledo": "OH03"}[plant]
    area = "MCH" if division == "Machining" else "ASM"
    center = f"{area}-{cell}"
    return {
        "division": division,
        "cell_no": cell,
        "plant": plant,
        "valid_from": start,
        "valid_to": end,
        "plant_code": plant_code,
        "work_center": center,
        "cost_center": f"{plant_code}-{area}",
        "line_description": f"{division} line {cell[-1]}".ljust(24),
        "asset_tag": f"EQ-{center}",
        "building": "B" if area == "ASM" else "A",
        "bay": f"{plant_code[-1]}{cell[-1]}",
        "calendar_id": "OH-MFG-7D",
        "time_zone": "America/New_York",
        "capacity_units_per_shift": 180 if area == "MCH" else 150,
        "shift_minutes": 480,
        "crew_size": 3 if area == "MCH" else 5,
        "maintenance_group": f"{plant_code}-PM",
        "supervisor_id": f"EMP-{plant_code[-1]}10{cell[-1]}",
        "change_reason": "RELOCATION" if start == MOVE else "INITIAL",
    }


class Part(NamedTuple):
    center: str
    name: str
    item: str
    revision: str
    cost_cents: int
    material: str


PARTS = [
    Part("MCH-C01", "Rotor", "RT-4120", "C", 8610, "4140 steel"),
    Part("MCH-C02", "Spindle", "SP-1300", "F", 14325, "4340 steel"),
    Part("ASM-C01", "Drive unit", "DU-8060", "B", 49600, "Drive kit"),
    Part("ASM-C02", "Gearbox", "GB-9050", "D", 73850, "Gear kit"),
]
# Characteristic, upper tolerance in micrometers and measuring instrument.
CHECKS = [("Runout", 15, "Dial indicator"), ("Flatness", 20, "CMM"), ("Clearance", 35, "Feeler gauge")]


def _production_order(n, shift, part: Part, assignment):
    line = n % len(PARTS)
    return {
        "order_no": f"MO-{10000 + n}",
        "part": part.name,
        "division": assignment["division"],
        "cell_no": assignment["cell_no"],
        "scheduled_at": shift,
        "units": 80 + (n * 13) % 60,
        "item_no": part.item,
        "item_revision": part.revision,
        "order_type": "MTS" if n % 3 else "MTO",
        "sales_order": None if n % 3 else f"SO-{51000 + n}",
        "plant_code": assignment["plant_code"],
        "work_center": part.center,
        "routing_no": f"RTG-{part.item}",
        "routing_revision": "03" if shift >= START + timedelta(days=35) else "02",
        "bom_no": f"BOM-{part.item}-{part.revision}",
        "planner_id": f"PLN-{line + 1:02}",
        "released_at": shift - timedelta(days=2),
        "due_at": shift + timedelta(days=1),
        "priority_code": "01" if n % 11 == 0 else "03",
        "order_uom": "EA",
        "standard_unit_cost_cents": part.cost_cents,
        "currency": "USD",
        "setup_minutes": 20 + 5 * line,
        "planned_run_minutes": 300,
    }


def _lot(n, order, material):
    day, line = divmod(n, len(PARTS))
    lot = f"LOT-{8000 + n}"
    item = order["item_no"]
    return {
        "lot_no": lot,
        "lot_label": f"{order['part']} / {lot}",
        "order_no": order["order_no"],
        "units": order["units"],
        "item_no": item,
        "item_revision": order["item_revision"],
        "plant_code": order["plant_code"],
        "created_at": order["released_at"] + timedelta(hours=8),
        "material_description": material.ljust(32),
        "supplier_no": f"V-{200 + line}",
        "supplier_lot": f"SUP-{line + 1}-{day // 3 + 1000}",
        "heat_no": f"HT-{line + 1}-{day // 3 + 5000}" if order["division"] == "Machining" else None,
        "purchase_order": f"PO-{61000 + len(PARTS) * (day // 3) + line}",
        "receipt_no": f"GR-{30000 + n}",
        "warehouse": f"{order['plant_code']}-WIP",
        "bin_location": f"{order['cell_no']}-{day % 8 + 1:02}",
        "container_id": f"PAL-{74000 + n}",
        "stock_uom": "EA",
        "serial_start": f"{item}-{day * 200 + 1:06}",
        "serial_end": f"{item}-{day * 200 + order['units']:06}",
        "certificate_required": "Y" if order["division"] == "Machining" else "N",
    }


def _inspection(number, lot, order, stage, hours, inspector):
    inspection = f"QC-{number:05}"
    completed = order["scheduled_at"] + timedelta(hours=hours)
    return {
        "inspection_no": inspection,
        "lot_no": lot["lot_no"],
        "division": order["division"],
        "cell_no": order["cell_no"],
        "stage": stage,
        "inspected_at": completed,
        "order_no": order["order_no"],
        "item_no": order["item_no"],
        "item_revision": order["item_revision"],
        "work_center": order["work_center"],
        "operation_no": "0010" if stage == "Setup" else "0090",
        "plan_no": f"QP-{order['item_no']}-{stage.upper()}",
        "plan_revision": order["item_revision"],
        "inspection_method": "First article" if stage == "Setup" else "Acceptance sampling",
        "sample_units": 1 if stage == "Setup" else 5,
        "lot_units": lot["units"],
        "inspector_id": inspector,
        "station_no": f"{order['work_center']}-QC",
        "started_at": completed - timedelta(minutes=18),
        "recorded_at": completed + timedelta(minutes=1),
        "source_system": "QMS",
        "external_reference": f" {inspection.replace('-', '')}  ",
    }


def _reading(index, day, inspection, position, check):
    test, limit, instrument = check
    deviation = (index * 17 + day * 7) % (limit + 3)
    passed = deviation <= limit
    return {
        "reading_no": f"R-{index + 1:05}",
        "inspection_no": inspection["inspection_no"],
        "characteristic": test,
        "deviation_um": deviation,
        "limit_um": limit,
        "in_spec": passed,
        "plan_no": inspection["plan_no"],
        "sequence_no": position * 10,
        "sample_statistic": "SINGLE" if inspection["stage"] == "Setup" else "MAX",
        "measurement_uom": "um",
        "instrument_type": instrument,
        "gauge_id": f"G-{inspection['work_center']}-{position}",
        "calibration_due_at": START + timedelta(days=95 + 7 * position),
        "resolution_um": 1,
        "measured_at": inspection["inspected_at"] - timedelta(minutes=16 - position * 4),
        "operator_id": inspection["inspector_id"],
        "ambient_temp_tenths_c": 195 + index % 11,
        "recording_mode": "MANUAL" if position == 3 else "AUTO",
        "result_code": "OK " if passed else "NOK",
        "defect_code": None if passed else f"D-{position:02}",
        "nonconformance_no": None if passed else f"NC-{index + 1:05}",
    }


def _work_order(number, task, index, result, inspection, assignment):
    outstanding = index % 4 != 0
    opened = inspection["inspected_at"] + timedelta(minutes=15)
    rework = task == "Rework"
    return {
        "work_order": f"WO-{number:04}",
        "reading_no": result["reading_no"],
        "task": task,
        "outstanding": outstanding,
        "nonconformance_no": result["nonconformance_no"],
        "lot_no": inspection["lot_no"],
        "order_no": inspection["order_no"],
        "plant_code": assignment["plant_code"],
        "work_center": inspection["work_center"],
        "cost_center": assignment["cost_center"],
        "requested_by": inspection["inspector_id"],
        "assigned_group": inspection["division"] if rework else "Quality",
        "priority_code": "P1" if inspection["stage"] == "Final" else "P2",
        "status_code": "OPEN" if outstanding else "CLOSED",
        "opened_at": opened,
        "due_at": opened + timedelta(hours=12 if rework else 24),
        "closed_at": None if outstanding else opened + timedelta(hours=2 if rework else 3),
        "estimated_minutes": 90 if rework else 20,
        "actual_minutes": None if outstanding else (70 if rework else 15) + index % 11,
        "requires_signoff": "N" if rework else "Y",
    }


def datasets() -> dict[str, list[dict]]:
    """Two divisions reuse cell numbers. A machining cell moves at the start of February."""
    cells = [
        _cell_assignment("Machining", "C01", "Cleveland", START, MOVE),
        _cell_assignment("Machining", "C02", "Cleveland", START),
        _cell_assignment("Assembly", "C01", "Dayton", START),
        _cell_assignment("Assembly", "C02", "Dayton", START),
        _cell_assignment("Machining", "C01", "Toledo", MOVE),
    ]
    production, lots, inspections, results, work = [], [], [], [], []
    for day in range(60):
        shift = START + timedelta(days=day)
        active = {c["work_center"]: c for c in cells if c["valid_from"] <= shift and (c["valid_to"] is None or shift < c["valid_to"])}
        for part in PARTS:
            n = len(production)
            assignment = active[part.center]
            order = _production_order(n, shift, part, assignment)
            lot = _lot(n, order, part.material)
            production.append(order)
            lots.append(lot)
            for stage, hours in [("Setup", 0), ("Final", 6)]:
                inspector = f"EMP-{8100 + (n + hours) % 13}"
                inspection = _inspection(len(inspections) + 1, lot, order, stage, hours, inspector)
                inspections.append(inspection)
                for position, check in enumerate(CHECKS, start=1):
                    index = len(results)
                    result = _reading(index, day, inspection, position, check)
                    results.append(result)
                    if result["in_spec"]:
                        continue
                    tasks = ["Rework", "Reinspect"] if index % 3 == 0 else ["Rework"]
                    for task in tasks:
                        work.append(_work_order(len(work) + 1, task, index, result, inspection, assignment))
    return {
        "erp_production_orders": production,
        "erp_lots": lots,
        "erp_cells": cells,
        "erp_inspections": inspections,
        "erp_results": results,
        "erp_work_orders": work,
    }


# Only these exact fixtures are eligible for the optional one-time upgrade.
ORIGINAL_COLUMNS = {
    "erp_production_orders": ["order_no", "part", "division", "cell_no", "scheduled_at", "units"],
    "erp_lots": ["lot_no", "lot_label", "order_no", "units"],
    "erp_cells": ["division", "cell_no", "plant", "valid_from", "valid_to"],
    "erp_inspections": ["inspection_no", "lot_no", "division", "cell_no", "stage", "inspected_at"],
    "erp_results": ["reading_no", "inspection_no", "characteristic", "deviation_um", "limit_um", "in_spec"],
    "erp_work_orders": ["work_order", "reading_no", "task", "outstanding"],
}


def _widen_existing(catalog, data):
    """Check the whole example before committing a new snapshot per table."""
    pending = []
    for name, rows in data.items():
        identifier = f"raw.{name}"
        if not catalog.table_exists(identifier):
            continue
        table = catalog.load_table(identifier)
        records = pa.Table.from_pylist(rows)
        current = table.scan(limit=len(rows) + 1).to_arrow()
        if current.equals(records):
            continue
        if not current.equals(records.select(ORIGINAL_COLUMNS[name])):
            raise ValueError(f"Refusing to widen {identifier} because it differs from the factory seed")
        pending.append((table, records))

    for table, records in pending:
        with table.transaction() as txn:
            with txn.update_schema() as update:
                update.union_by_name(records.schema)
            txn.overwrite(records)
        print(f"Widened {'.'.join(table.name())} to {records.num_columns} columns")


def seed(runner: Runner, *, widen_existing: bool = False) -> None:
    catalog = runner.catalog
    catalog.create_namespace_if_not_exists("raw")
    data = datasets()
    if widen_existing:
        _widen_existing(catalog, data)
    for name, rows in data.items():
        identifier = f"raw.{name}"
        if catalog.table_exists(identifier):
            if not widen_existing:
                print(f"Preserving {identifier}")
            continue
        records = pa.Table.from_pylist(rows)
        with catalog.create_table_transaction(identifier, schema=records.schema, properties={"format-version": "2"}) as txn:
            txn.append(records)
        print(f"Created {identifier} ({len(rows)} rows)")


def publish(url: str) -> None:
    """Leave each installed publication alone on subsequent runs."""
    root = url.rstrip("/") + "/ontology"
    # The active model decides between the SQL and typed versions, so an older volume keeps what it has.
    version = request(f"{root}/object-types")["ProductionLot"]["pipeline"].partition("@")[2]
    for filename in ["lots", "observations", "quality", "production", "gauges", "lot_gauges"]:
        body = yaml.safe_load((HERE / f"{filename}.yaml").read_text())
        target = body["pipeline"] = body["pipeline"].partition("@")[0] + "@" + version
        try:
            with urlopen(f"{root}/publications/{target}", timeout=10):
                print(f"Preserving {target}")
                continue
        except HTTPError as exc:
            if exc.code != 404:
                raise
        request(f"{root}/bindings/validate", body)
        revision = request(f"{root}/bindings", body)
        run = request(f"{root}/runs", {"binding_id": revision["id"], "request_id": str(uuid4())})
        deadline = monotonic() + 90
        while run["status"] in ("queued", "running"):
            if monotonic() > deadline:
                raise TimeoutError(f"Check worker logs for run {run['id']}")
            sleep(0.25)
            run = request(f"{root}/runs/{run['id']}")
        if run["status"] != "succeeded":
            raise RuntimeError(run)
        print(f"Published {target} (run {run['id']})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, default=Path(".ontology"))
    parser.add_argument("--url", help="Also publish missing factory examples through the local API")
    parser.add_argument("--widen-existing", action="store_true", help="Add columns to unmodified original factory tables, retaining prior snapshots")
    args = parser.parse_args()
    seed(Runner(args.home), widen_existing=args.widen_existing)
    if args.url:
        publish(args.url)
