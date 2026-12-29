"""Pipelines that run their own code, against a stand-in for Docker that honours the same command, files and streams."""

import sys
from uuid import uuid4

import pytest
from refresh_factory import POLICIES, PREVIEW, selection

from ontology.model import PipelineDefinition, Python
from src.schemas.ontology.catalog import ModelProvider
from src.services.ontology.run.answers import Answer
from src.worker import run_once

RUNS = "/ontology/runs"
IMAGE = "sha256:" + "a" * 64
DOCKER = """
import json, os, signal, sys, time
from pathlib import Path
import pyarrow as pa

here = Path(__file__).parent
command, *args = sys.argv[1:]
if command == "kill":
    os.kill(int((here / args[0]).read_text()), signal.SIGKILL)
    sys.exit()
assert command == "run" and "--network=none" in args and "--read-only" in args and args[-4:-1] == [{image!r}, "project:project", "run"]
name = next(item.removeprefix("--name=") for item in args if item.startswith("--name="))
(here / name).write_text(str(os.getpid()))
mounts = dict(reversed([part.partition("=")[2] for part in item.split(",")[1:3]]) for item in args if item.startswith("--mount="))
inputs, outputs = Path(mounts["/inputs"]), Path(mounts["/outputs"])
request = json.loads((inputs / "request.json").read_text())
read = lambda name: pa.ipc.open_file(inputs / (name + ".arrow")).read_all().to_pylist()
engine = (here / "engine").read_text()
if engine == "stuck":
    time.sleep(30)
if engine == "broken":
    print("Traceback", "ValueError: No such depot", sep=chr(10), file=sys.stderr)
    sys.exit(1)
if args[-1] == "seen_orders":
    seen = {{row["id"]: row["times"] for row in read("previous_seen_orders")}} if "previous_seen_orders" not in request["absent"] else {{}}
    rows = [{{"id": row["id"], "times": seen.get(row["id"], 0) + 1}} for row in read("raw_work_orders") if row["is_open"]]
    steps = ["select_open", "count_times"]
elif args[-1] == "due_orders":
    rows = [{{"id": row["id"], "day": request["parameters"]["day"]}} for row in read("dataset_seen_orders")]
    steps = ["add_day"]
else:
    texts = [row["id"] for row in read("dataset_seen_orders")]
    print(json.dumps({{"model": "vendor/small", "prompt": "How many?", "schema": {{}}, "inputs": texts}}), flush=True)
    rows = [{{"total": sum(int(reply["answer"] or 0) for reply in json.loads(sys.stdin.readline()))}}]
    steps = ["count_orders"]
if engine == "random":
    rows[0]["times"] = time.time_ns()
if engine == "renamed":
    steps = ["something_else"]
schema = {{"id": pa.string(), "times": pa.int64(), "day": pa.string(), "total": pa.int64()}}
table = pa.table({{key: pa.array([row[key] for row in rows], schema[key]) for key in rows[0]}})
with pa.ipc.new_file(outputs / "result.arrow", table.schema) as writer:
    writer.write_table(table)
sample = {{"fields": list(rows[0]), "rows": rows[:2]}}
report = {{"engine": "stand-in 1", "rows": dict.fromkeys(steps, len(rows)), "samples": dict.fromkeys(steps, sample)}}
(outputs / "report.json").write_text(json.dumps(report))
"""


def step(name, *inputs):
    return {"operation": "python", "id": name, "inputs": list(inputs)}


def define(name, inputs, fields, steps, version=1, **query):
    return PipelineDefinition.model_validate(
        {
            "name": name,
            "version": version,
            "inputs": inputs,
            "query": {"image": IMAGE, "project": "project:project", "steps": steps, "output": steps[-1]["id"], **query},
            "output": {"fields": fields, "key": [next(iter(fields))]},
        }
    )


SEEN = {"id": "string", "times": "int"}
SEEN_ORDERS = define(
    "seen_orders",
    {
        "raw_work_orders": {"fields": {"id": "string", "is_open": "boolean"}, "key": ["id"]},
        "previous_seen_orders": {"fields": SEEN, "key": ["id"], "optional": True},
    },
    SEEN,
    [step("select_open", "raw_work_orders"), step("count_times", "select_open", "previous_seen_orders")],
)
READ = {"dataset_seen_orders": {"fields": SEEN, "key": ["id"]}}
DUE_ORDERS = define(
    "due_orders", READ, {"id": "string", "day": "string"}, [step("add_day", "dataset_seen_orders")], parameters={"day": "date"}
)
ORDER_COUNT = define("order_count", READ, {"total": "int"}, [step("count_orders", "dataset_seen_orders")], models=["vendor/small"])


@pytest.fixture
def engine(installation, tmp_path, monkeypatch):
    """Choose how the image behaves."""
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "docker.py").write_text(DOCKER.format(image=IMAGE))
    docker = folder / "docker"
    docker.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{folder / "docker.py"}" "$@"\n')
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    installation.runtimes.installed["image"] = Python(engine="python", seconds=10)
    for definition in (SEEN_ORDERS, DUE_ORDERS, ORDER_COUNT):
        installation.pipeline_definitions[definition.identifier] = definition

    def behave(name):
        (folder / "engine").write_text(name)

    behave("steady")
    return behave


def request(definition):
    tables = {"raw": "raw.", "dataset": "published.", "previous": "published."}
    sources = {}
    for name, spec in definition.inputs.items():
        kind, _, relation = name.partition("_")
        sources[name] = {"table": tables[kind] + relation, "columns": {field: field for field in spec.fields}}
    return {"pipeline": definition.identifier, "sources": sources}


def bind(client, definition):
    response = client.post("/ontology/bindings", json=request(definition))
    assert response.status_code == 201, response.text
    assert response.json()["runtime"] == "image"
    return response.json()["id"]


def submit(client, binding_id, **body):
    return client.post(RUNS, json={"binding_id": binding_id, "request_id": str(uuid4()), **body})


def finish(client, installation, response, status="succeeded"):
    assert response.status_code == 202, response.text
    assert run_once(installation)
    run = client.get(f"{RUNS}/{response.json()['id']}").json()
    assert run["status"] == status, run["error"]
    return run


def rows(client, run, step=None):
    response = client.get(f"{RUNS}/{run['id']}/{f'steps/{step}/' if step else ''}rows", params={"limit": 3})
    assert response.status_code == 200, response.text
    return {tuple(row.values()) for row in response.json()["rows"]}


def test_a_pipeline_continues_its_own_result(client, installation, engine):
    binding = bind(client, SEEN_ORDERS)
    first = finish(client, installation, submit(client, binding))
    assert first["engine_version"] == "stand-in 1"
    assert first["inputs"].keys() == {"raw.work_orders"}
    assert first["rows"] == {"raw_work_orders": 3, "select_open": 3, "count_times": 3}
    assert rows(client, first) == {("1", 1), ("2", 1), ("3", 1)}
    assert rows(client, first, "count_times") == {("1", 1), ("2", 1)}
    assert client.get(f"{RUNS}/{first['id']}/steps/unknown/rows").status_code == 404

    active = submit(client, binding)
    assert submit(client, binding).status_code == 409
    second = finish(client, installation, active)
    assert second["inputs"]["published.seen_orders"] == first["output"]
    assert {times for _, times in rows(client, second)} == {2}
    # New code continues the same history under the next version.
    changed = SEEN_ORDERS.model_copy(update={"version": 2})
    installation.pipeline_definitions[changed.identifier] = changed
    newer = bind(client, changed)
    assert {times for _, times in rows(client, finish(client, installation, submit(client, newer)))} == {3}
    assert {times for _, times in rows(client, finish(client, installation, submit(client, newer, restart=True)))} == {1}

    replay = client.post(f"{RUNS}/{second['id']}/replay", json={"request_id": str(uuid4())})
    replay = finish(client, installation, replay)
    assert replay["inputs"] == second["inputs"] and rows(client, replay) == rows(client, second)
    engine("random")
    replay = client.post(f"{RUNS}/{second['id']}/replay", json={"request_id": str(uuid4())})
    assert "differs" in finish(client, installation, replay, "failed")["error"]


def test_a_reader_gets_the_published_result_and_its_parameters(client, installation, engine):
    early = client.post("/ontology/bindings", json=request(DUE_ORDERS))
    assert early.status_code == 409 and "seen_orders@1" in early.json()["detail"]
    upstream = finish(client, installation, submit(client, bind(client, SEEN_ORDERS)))
    due = bind(client, DUE_ORDERS)
    for parameters in ({}, {"day": "soon"}, {"day": "2026-01-31", "extra": "1"}):
        assert submit(client, due, parameters=parameters).status_code == 422
    assert submit(client, due, parameters={"day": "2026-01-31"}, restart=True).status_code == 422
    run = finish(client, installation, submit(client, due, parameters={"day": "2026-01-31"}))
    assert run["inputs"] == {"published.seen_orders": upstream["output"]}
    assert run["parameters"] == {"day": "2026-01-31"}
    assert {day for _, day in rows(client, run)} == {"2026-01-31"}
    replay = client.post(f"{RUNS}/{run['id']}/replay", json={"request_id": str(uuid4())})
    assert finish(client, installation, replay)["parameters"] == run["parameters"]
    preview = {item["pipeline"]: item for item in client.post(PREVIEW, json={}).json()}
    assert {"reason": "missing_parameter", "dependency": "day"} in preview["due_orders@1"]["blockers"]
    assert client.put(f"{POLICIES}/due_orders@1", json=selection(due)).status_code == 409


def test_a_day_can_default_to_today(client, installation, engine):
    finish(client, installation, submit(client, bind(client, SEEN_ORDERS)))
    plan = DUE_ORDERS.query.model_copy(update={"defaults": {"day": "today"}})
    installation.pipeline_definitions[DUE_ORDERS.identifier] = daily = DUE_ORDERS.model_copy(update={"query": plan})
    due = bind(client, daily)
    body = {"binding_id": due, "request_id": str(uuid4())}
    first, again = (client.post(RUNS, json=body) for _ in range(2))
    assert first.json()["id"] == again.json()["id"]
    assert finish(client, installation, first)["parameters"] == {"day": first.json()["created_at"][:10]}
    assert client.post(RUNS, json=body | {"parameters": {"day": "2026-01-31"}}).status_code == 409
    chosen = finish(client, installation, submit(client, due, parameters={"day": "2026-01-31"}))
    assert chosen["parameters"] == {"day": "2026-01-31"}
    preview = {item["pipeline"]: item for item in client.post(PREVIEW, json={}).json()}
    assert "missing_parameter" not in {item["reason"] for item in preview["due_orders@1"]["blockers"]}


@pytest.mark.parametrize(
    "behavior, error",
    [
        ("broken", "ValueError: No such depot"),
        ("renamed", "The image ran other steps than its definition declares"),
        ("stuck", "The pipeline worked for more than 1 seconds"),
    ],
)
def test_a_failed_image_publishes_nothing(client, installation, engine, behavior, error):
    installation.runtimes.installed["image"] = Python(engine="python", seconds=1)
    engine(behavior)
    run = finish(client, installation, submit(client, bind(client, SEEN_ORDERS)), "failed")
    assert run["error"] == error
    assert client.get("/ontology/publications/seen_orders@1").status_code == 404


def test_only_a_worker_with_docker_claims_an_image(client, installation, engine, monkeypatch, register, tmp_path):
    waiting = submit(client, bind(client, SEEN_ORDERS))
    monkeypatch.setenv("PATH", str(tmp_path))
    mapping = submit(client, register())
    finish(client, installation, mapping)
    assert not run_once(installation)
    assert client.get(f"{RUNS}/{waiting.json()['id']}").json()["status"] == "queued"


def test_a_model_is_asked_once_and_its_answers_are_kept(client, installation, engine, monkeypatch):
    asked = []
    down = {"2"}

    def provider(question, text):
        if text in down:
            raise TimeoutError
        asked.append(text)
        return Answer(None, "Refused") if text == "3" else Answer("5", usage={"cost": 0.01})

    monkeypatch.setattr("src.worker.OpenRouter", lambda key_env: provider)
    finish(client, installation, submit(client, bind(client, SEEN_ORDERS)))
    binding = bind(client, ORDER_COUNT)
    unanswered = finish(client, installation, submit(client, binding), "failed")
    assert unanswered["error"] == "3 questions for vendor/small have no saved answer, and this installation has no model provider"

    installation.models = ModelProvider(provider="openrouter", key_env="MODEL_KEY")
    waiting = finish(client, installation, submit(client, binding), "queued")
    assert waiting["retry_at"] and "TimeoutError" in waiting["error"]
    down.clear()
    run = finish(client, installation, submit(client, binding))
    assert rows(client, run) == {(10,)}
    assert sorted(asked) == ["1", "2", "3"]

    installation.models = None
    replay = client.post(f"{RUNS}/{run['id']}/replay", json={"request_id": str(uuid4())})
    assert rows(client, finish(client, installation, replay)) == {(10,)}
    assert len(asked) == 3
