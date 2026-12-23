'''Standalone spoke CLI. A named PyIceberg catalog and runtime inventory belong to the deployment.'''

import argparse
import json
import sys
from pathlib import Path

from .iceberg import land
from .model import Binding, PipelineDefinition, Runtimes
from .runner import Runner


def parser() -> argparse.ArgumentParser:
    '''Operators can inspect individual runs or the current publication.'''
    cli = argparse.ArgumentParser(prog="ontology", description=__doc__)
    cli.add_argument("--home", type=Path, default=Path(".ontology"), help="persistent spoke state directory")
    cli.add_argument("--catalog", default="local", help="configured PyIceberg catalog (default: local SQLite)")
    cli.add_argument("--runtimes", type=Path, help="spoke runtime inventory YAML")
    sub = cli.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("land", help="load one Parquet file into a new raw Iceberg table")
    ingest.add_argument("name", help="table name within the raw namespace")
    ingest.add_argument("file", type=Path)
    run = sub.add_parser("run", help="check and publish a full refresh")
    run.add_argument("pipeline_definition", type=Path, help="trusted pipeline definition")
    run.add_argument("binding", type=Path, help="field mapping")
    run.add_argument("--runtime", help="override the installation default")
    replay = sub.add_parser("replay", help="rerun pinned inputs without changing the published result")
    replay.add_argument("id")
    replay.add_argument("--runtime", help="override original runtime for a compatibility check")
    sub.add_parser("history", help="list successful and failed runs")
    describe = sub.add_parser("describe", help="inspect the pinned run manifest")
    describe.add_argument("id")
    preview = sub.add_parser("preview", help="read the first 20 rows of any successful run")
    preview.add_argument("id")
    show = sub.add_parser("show", help="read a bounded preview of the published result")
    show.add_argument("pipeline", help="versioned identifier, e.g. failures_by_site@1")
    show.add_argument("--limit", type=int, default=20)
    return cli


def main(argv=None) -> int:
    '''Commands return JSON on success and a nonzero exit status on failure.'''
    args = parser().parse_args(argv)
    try:
        runtimes = Runtimes.load(args.runtimes) if args.runtimes else None
        runner = Runner(args.home, args.catalog, runtimes)
        if args.command == "land":
            print(land(runner.catalog, args.name, args.file).model_dump_json(indent=2))
        elif args.command == "preview":
            print(json.dumps(runner.read(runner.get(args.id), 20).to_pylist(), default=str, indent=2))
        elif args.command == "history":
            print(json.dumps(runner.history(), indent=2))
        elif args.command == "describe":
            print(runner.get(args.id).model_dump_json(indent=2))
        elif args.command == "show":
            if not 1 <= args.limit <= 1000:
                raise ValueError("limit must be between 1 and 1000")
            current = runner.current(args.pipeline)
            print(json.dumps(runner.read(current, args.limit).to_pylist(), default=str, indent=2))
        else:
            if args.command == "run":
                run = runner.run(PipelineDefinition.load(args.pipeline_definition), Binding.load(args.binding), args.runtime)
            else:
                run = runner.replay(args.id, args.runtime)
            print(run.model_dump_json(exclude={"pipeline", "binding"}, indent=2))
    except Exception as exc:  # noqa: BLE001 - turn backend failures into a nonzero command exit
        print(f"ontology: {exc}", file=sys.stderr)
        return 1
    return 0
