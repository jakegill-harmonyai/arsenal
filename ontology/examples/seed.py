'''Seed synthetic fleet and manufacturing data without replacing existing tables.'''

import argparse
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import yaml

from ontology.runner import Runner


def seed(runner: Runner, example: str = "fleet") -> None:
    '''The depot handoff and repeated work orders exercise time and counting rules.'''
    first, move = (datetime(2026, m, 1, tzinfo=UTC) for m in (1, 2))
    data = {
        "batch_inspections": {"inspection": ["42"], "lot": ["42"]},
        "vehicles": {"vehicle_ref": ["42"], "fleet_number": ["West 42"]},
        "batches": {"lot_ref": ["42"], "lot_label": ["Mill 42"]},
        "inspections": {
            "id": ["a", "b"],
            "fleet_id": ["west"] * 2,
            "vehicle": ["42"] * 2,
            "finished_at": [first, move],
        },
        "depots": {
            "fleet_id": ["west", "west", "east"],
            "vehicle": ["42"] * 3,
            "depot": ["North", "South", "East"],
            "assigned_at": [first, move, first],
            "released_at": [move, None, None],
        },
        "checks": {"id": ["c1", "c2", "c3"], "inspection_id": ["a", "a", "b"], "passed": [False, False, False]},
        "work_orders": {"id": ["1", "2", "3"], "check_id": ["c1"] * 3, "is_open": [True] * 3},
        "quality_log": {"inspection": ["42"], "plant": ["Mill"], "recorded_at": [first]},
        "measurements": {"reading": ["m1", "m2"], "inspection": ["42", "42"], "within_tolerance": [False, True]},
    }
    inventory = yaml.safe_load(Path(__file__).with_name(f"registry.{example}.yaml").read_text())
    catalog = runner.catalog
    catalog.create_namespace_if_not_exists("raw")
    for name, columns in data.items():
        identifier = f"raw.{name}"
        if identifier not in inventory["tables"]:
            continue
        if catalog.table_exists(identifier):
            print(f"Preserving {identifier}")
            continue
        records = pa.table(columns)
        table = catalog.create_table(identifier, schema=records.schema, properties={"format-version": "2"})
        table.append(records)
        print(f"Created {identifier}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, default=Path(".ontology"))
    parser.add_argument("--catalog", default="local")
    parser.add_argument("--example", choices=["fleet", "manufacturer"], default="fleet")
    args = parser.parse_args()
    seed(Runner(args.home, args.catalog), args.example)
