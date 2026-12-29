"""Run a pipeline's own code in its reviewed image, with no network, credentials or access to this service."""

import json
import logging
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from shutil import which
from tempfile import TemporaryFile
from threading import Event, Timer

import yaml
from pydantic import Field

from .model import Model, Name, PipelineDefinition, Python, PythonPlan, Sample

logger = logging.getLogger(__name__)

MAX_REPORT = 1024 * 1024
MAX_ERROR = 16 * 1024
_ISOLATED = [
    "docker",
    "run",
    "--rm",
    "--pull=never",
    "--network=none",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=128",
]

# Answers what a transform asks a model, one batch at a time. The image has no key of its own.
Ask = Callable[[dict], list[dict]]


class Report(Model):
    """What the image says it did. The rows themselves arrive as Arrow files."""

    engine: str = Field(max_length=128)
    rows: dict[Name, int]
    samples: dict[Name, Sample]


def available() -> bool:
    return which("docker") is not None


def describe(image: str, project: str) -> list[PipelineDefinition]:
    """Ask the image which pipelines it holds. Nothing outside the image reads their code."""
    result = subprocess.run([*_ISOLATED, image, project, "describe", f"--image={image}"], stdout=subprocess.PIPE, timeout=120, check=False)
    if result.returncode:
        raise ValueError(f"The image could not describe {project}")
    definitions = [PipelineDefinition.model_validate(item) for item in json.loads(result.stdout)["definitions"]]
    if any(not isinstance(item.query, PythonPlan) or (item.query.image, item.query.project) != (image, project) for item in definitions):
        raise ValueError("The image described another image")
    return definitions


def install(tag: str, project: str, folder: Path, names: list[str] | None = None) -> dict[str, bool]:
    """Write one definition file per pipeline and say which are new. An installed version never changes, so new code adds the next one."""
    image = subprocess.check_output(["docker", "image", "inspect", "--format={{.Id}}", tag], text=True).strip()
    definitions = {item.name: item for item in describe(image, project)}
    if unknown := set(names or []) - definitions.keys():
        raise ValueError(f"Unknown pipelines {sorted(unknown)}. Expected some of {sorted(definitions)}")
    folder.mkdir(parents=True, exist_ok=True)
    installed = {}
    for name in names or definitions:
        earlier = [PipelineDefinition.load(path) for path in folder.glob(f"{name}@*.yaml")]
        latest = max(earlier, key=lambda item: item.version, default=None)
        definition = definitions[name].model_copy(update={"version": latest.version if latest else 1})
        if new := definition != latest:
            definition = definition.model_copy(update={"version": latest.version + 1 if latest else 1})
            text = yaml.safe_dump(definition.model_dump(mode="json"), sort_keys=False, width=120)
            (folder / f"{definition.identifier}.yaml").write_text(text)
        installed[definition.identifier] = new
    # A later build may take the tag. Keep the image for as long as a definition names it.
    subprocess.run(["docker", "image", "tag", image, f"{tag.partition(':')[0]}:{image.removeprefix('sha256:')[:12]}"], check=True)
    return installed


def execute(plan: PythonPlan, pipeline: str, run: str, config: Python, inputs: Path, outputs: Path, ask: Ask | None) -> Report:
    """Questions arrive on the image's stdout and answers return on its stdin, one JSON line each way."""
    if os.getuid() == 0:
        os.chown(outputs, 10001, 10001)
    name = f"ontology-{run}"
    command = [
        *_ISOLATED,
        "--interactive",
        f"--name={name}",
        f"--cpus={config.cpus}",
        f"--memory={config.memory_gb}g",
        f"--user={os.getuid() or 10001}:{os.getgid() or 10001}",
        f"--mount=type=bind,src={inputs},dst=/inputs,readonly",
        f"--mount=type=bind,src={outputs},dst=/outputs",
        plan.image,
        plan.project,
        "run",
        pipeline,
    ]
    with TemporaryFile("w+") as errors:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            try:
                while line := _read(process, name, config.seconds):
                    if ask is None:
                        raise ValueError("This installation has no model to answer the pipeline")
                    process.stdin.write(json.dumps(ask(json.loads(line))) + "\n")
                    process.stdin.flush()
            except BaseException:
                _stop(name)
                raise
        if process.returncode:
            errors.seek(max(0, errors.seek(0, os.SEEK_END) - MAX_ERROR))
            lines = errors.read().strip().splitlines()
            logger.warning("Run %s failed in its image\n%s", run, "\n".join(lines))
            raise ValueError(lines[-1] if lines else f"The image stopped with status {process.returncode}")
    report = outputs / "report.json"
    if report.is_symlink() or not report.is_file() or report.stat().st_size > MAX_REPORT:
        raise ValueError("The image did not return a valid report")
    return Report.model_validate_json(report.read_bytes())


def _stop(name: str) -> None:
    # Killing the client alone would leave its container running.
    subprocess.run(["docker", "kill", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def _read(process: subprocess.Popen, name: str, seconds: int) -> str:
    """Wait for the next question, or for the end of the run."""
    expired = Event()

    def stop():
        expired.set()
        _stop(name)

    limit = Timer(seconds, stop)
    limit.start()
    try:
        line = process.stdout.readline()
    finally:
        limit.cancel()
    if expired.is_set():
        raise ValueError(f"The pipeline worked for more than {seconds} seconds")
    return line
