'''Standalone ingestion, publication and replay through the command line.'''

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from examples.seed import seed
from ontology.cli import main
from ontology.runner import Runner

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_land_parquet_create_only(tmp_path, capsys):
    '''Importing the same file twice must preserve the first snapshot.'''
    source = tmp_path / "input.parquet"
    data = pa.table({"key": [1, 2], "amount": [4, 5]})
    pq.write_table(data, source)
    args = ["--home", str(tmp_path), "land", "imports", str(source)]
    assert main(args) == 0
    ref = json.loads(capsys.readouterr().out)
    assert ref["table"] == "raw.imports"
    assert main(args) == 1
    table = Runner(tmp_path).catalog.load_table("raw.imports")
    assert table.current_snapshot().snapshot_id == ref["snapshot_id"]
    assert table.scan().to_arrow().to_pylist() == data.to_pylist()


def test_propose_input_never_changes_a_reviewed_one(tmp_path, capsys):
    '''A landed table adds one entry to the input file of a Python pipeline project.'''
    source, pins = tmp_path / "input.parquet", tmp_path / "raw.json"
    pq.write_table(pa.table({"key": [1], "note": ["a"]}), source)
    for name in ("order_lines", "orders"):
        assert main(["--home", str(tmp_path), "land", name, str(source)]) == 0
        assert main(["--home", str(tmp_path), "propose-input", f"raw.{name}", str(pins)]) == 0
    inputs = json.loads(pins.read_text())
    assert [(name, item["id"], item["columns"]) for name, item in inputs.items()] == [
        ("order_lines", "raw.order_lines", "OrderLines"),
        ("orders", "raw.orders", "Orders"),
    ]
    assert inputs["orders"]["iceberg"]["fields"][1] == {"id": 2, "name": "note", "type": "string", "required": False}
    before = pins.read_text()
    assert main(["--home", str(tmp_path), "propose-input", "raw.orders", str(pins)]) == 1
    assert "already in raw.json" in capsys.readouterr().err and pins.read_text() == before


def test_cli_run_show_replay(tmp_path, capsys):
    '''Separate commands share the published result and its source history.'''
    seed(Runner(tmp_path), "manufacturer")
    capsys.readouterr()

    def command(*args):
        assert main(["--home", str(tmp_path), *args]) == 0
        return json.loads(capsys.readouterr().out)

    run = command("run", str(EXAMPLES / "inspections.yaml"), str(EXAMPLES / "manufacturer.yaml"))
    assert command("show", "failures_by_site@1")[0]["site"] == "Mill"
    replay = command("replay", run["id"])
    assert command("preview", replay["id"]) == command("preview", run["id"])
    assert command("history")[0]["replay_of"] == run["id"]
    assert command("describe", replay["id"])["inputs"] == run["inputs"]


def test_missing_input_fails_without_publication(tmp_path, capsys):
    '''Missing source tables fail before a run enters the ledger.'''
    args = ["--home", str(tmp_path), "run", str(EXAMPLES / "inspections.yaml"), str(EXAMPLES / "fleet.yaml")]
    assert main(args) == 1
    assert "raw.checks" in capsys.readouterr().err
    assert Runner(tmp_path).history() == []
