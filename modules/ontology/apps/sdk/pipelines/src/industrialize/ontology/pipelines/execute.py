"""Image entry point. Read only the staged Arrow inputs and write one validated result."""

import argparse
import json
import math
import os
import sys
from datetime import date
from importlib import import_module
from pathlib import Path
from threading import Lock

import polars as pl

from .inputs import Previous
from .models import Ask, Questions, Reply
from .pipeline import Pipeline, Project, Sample

# The samples only illustrate a run, so a wide one is dropped before it can fail the run.
MAX_SAMPLES = 768 * 1024


def describe(project: Project, image: str, reference: str) -> dict:
    """Every pipeline definition in this image, producers before their readers."""
    names = project.upstream()
    return {"definitions": [project[name].definition(image, reference).model_dump(mode="json") for name in names]}


def _runner() -> Ask:
    """Ask over the image's own stdin and stdout, one JSON line each way. The image has no network and no key."""
    # Anything else the authored code prints goes to stderr, so it cannot be read as a question.
    questions = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    turn = Lock()

    def ask(asked: Questions) -> list[Reply]:
        with turn:
            questions.write(json.dumps(asked) + "\n")
            questions.flush()
            if not (line := sys.stdin.readline()):
                raise RuntimeError(f"The runner stopped answering for {asked['model']}")
            return json.loads(line)

    return ask


def evaluate(pipeline: Pipeline, inputs: Path, outputs: Path, ask: Ask | None = None) -> dict:
    """Run on the files staged for this run. Each is named after its input in the definition."""
    plan = pipeline.plan()
    request = json.loads((inputs / "request.json").read_bytes())
    given = request["parameters"]
    if given.keys() != plan.parameters.keys():
        raise ValueError(f"Expected parameters {sorted(plan.parameters)}, received {sorted(given)}")
    values = {name: plan.parameters[name].parse(value) for name, value in given.items()}
    fixtures = {}
    for name, source in plan.sources.items():
        if source.name in request["absent"]:
            # Only a pipeline's own earlier result can be absent, so no other input is dropped by accident.
            if not isinstance(source, Previous):
                raise ValueError(f"{name} was not supplied")
            continue
        fixtures[name] = pl.read_ipc(inputs / f"{source.name}.arrow", memory_map=False)
    result = pipeline.candidate(fixtures, parameters=values, ask=ask)
    ((_, data),) = result.outputs.items()
    data.write_ipc(outputs / "result.arrow")

    steps = {step: result.samples[step] for step in plan.steps}
    samples = {name: _sample(sample) for name, sample in steps.items()}
    if len(json.dumps(samples)) > MAX_SAMPLES:
        samples = {}
    return {
        "engine": f"polars {pl.__version__}",
        "rows": {name: sample.total for name, sample in steps.items()},
        "samples": samples,
    }


def _sample(sample: Sample) -> dict:
    return {
        "fields": sample.rows.columns,
        "rows": [{name: _plain(value) for name, value in row.items()} for row in sample.rows.iter_rows(named=True)],
    }


def _plain(value: object) -> object:
    """Keep the exact digits of a decimal and the exact text of a date."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, str | int):
        return value
    if isinstance(value, list | dict):
        return json.dumps(value, default=str, ensure_ascii=False)
    return value.isoformat() if isinstance(value, date) else str(value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", help="Trusted module:project inside this image")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("describe", help="Print the definition of every pipeline")
    show.add_argument("--image", required=True, help="This image's own digest, which it cannot read itself")
    run = commands.add_parser("run", help="Run one pipeline on /inputs")
    run.add_argument("pipeline")
    args = parser.parse_args()
    module, _, name = args.project.partition(":")
    project = getattr(import_module(module), name)
    if not isinstance(project, Project):
        raise TypeError("Expected a Project")
    if args.command == "describe":
        print(json.dumps(describe(project, args.image, args.project)))
        return
    report = evaluate(project[args.pipeline], Path("/inputs"), Path("/outputs"), _runner())
    Path("/outputs/report.json").write_text(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
