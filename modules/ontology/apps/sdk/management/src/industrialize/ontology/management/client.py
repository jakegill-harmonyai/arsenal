"""One explicit spoke per session. The spoke retains all durable work."""

import difflib
import json
import os
import time
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel

from . import ontology, registrar
from ._transport import endpoint
from .comparison import required_shapes, shapes

TARGETS = ("dev-local", "staging", "production")


@dataclass(frozen=True)
class Target:
    name: str
    ontology: str
    registrar: str

    def __post_init__(self):
        if self.name not in TARGETS:
            raise ValueError("Choose dev-local, staging or production")
        endpoint(self.ontology)
        endpoint(self.registrar)

    @classmethod
    def load(cls, name: str, config: Path | None = None) -> "Target":
        path = config or Path(
            os.environ.get(
                "INDUSTRIALIZE_CONFIG", "~/.config/industrialize/targets.toml"
            )
        )
        with path.expanduser().open("rb") as stream:
            targets = tomllib.load(stream)["targets"]
        if name not in targets:
            raise ValueError(f"Target {name!r} is not configured")
        return cls(name=name, **targets[name])


def diff(before, after) -> str:
    def lines(value):
        if isinstance(value, BaseModel):
            value = value.model_dump(mode="json", exclude_unset=True)
        return json.dumps(value, sort_keys=True, indent=2).splitlines(True)

    return "".join(
        difflib.unified_diff(lines(before), lines(after), "current", "proposed")
    )


def pages(fetch: Callable, **params) -> Iterator:
    """Iterate cursor pages without holding a second copy of the result."""
    while True:
        page = fetch(**params)
        yield from page.items
        if not page.has_more:
            return
        if not page.next_cursor or params.get("cursor") == page.next_cursor:
            raise ValueError("Missing or repeated continuation cursor")
        params["cursor"] = page.next_cursor


def wait_for(fetch: Callable, *, timeout: float = 120, interval: float = 0.5):
    """Return the terminal record, including failed or cancelled runs. Never resubmit."""
    deadline = time.monotonic() + timeout
    while True:
        job = fetch()
        if job.status not in ("queued", "running"):
            return job
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Still {job.status}. Resume polling job {job.id}.")
        time.sleep(min(interval, remaining))


class Pipelines:
    def __init__(self, api: ontology.Client):
        self.api = api

    def create_draft(self, **spec) -> ontology.PipelineDraftRead:
        return self.api.create_pipeline_draft(
            ontology.PipelineSpec.model_validate(spec)
        )

    def edit(self, draft_id: int, version: int, **spec) -> ontology.PipelineDraftRead:
        return self.api.edit_pipeline_draft(
            {"version": version, "spec": spec}, draft_id=draft_id
        )

    def validate(self, draft_id: int) -> ontology.PipelineCheck:
        return self.api.validate_pipeline_draft(draft_id=draft_id)

    def finalize(
        self, draft_id: int, review: ontology.PipelineCheck
    ) -> ontology.PipelineDraftRead:
        if review.issues or not review.review_token:
            raise ValueError("Resolve draft issues before finalizing")
        return self.api.finalize_pipeline_draft(
            {"version": review.version, "review_token": review.review_token},
            draft_id=draft_id,
        )

    def run(
        self,
        binding_id: int,
        *,
        kind: Literal["validation", "refresh"],
        request_id: UUID | str,
    ):
        if kind not in ("validation", "refresh"):
            raise ValueError("Choose validation or refresh explicitly")
        return self.api.append_run(
            {"binding_id": binding_id, "kind": kind, "request_id": str(request_id)}
        )

    def wait(self, run_id: int, *, timeout: float = 120) -> ontology.RunDetailRead:
        return wait_for(lambda: self.api.get_run(run_id=run_id), timeout=timeout)


class _InspectOnly:
    def request(self, method, *args, **kwargs):
        if method != "GET":
            raise PermissionError("Production is inspection only")
        return super().request(method, *args, **kwargs)


class _InspectOntology(_InspectOnly, ontology.Client):
    pass


class _InspectRegistrar(_InspectOnly, registrar.Client):
    pass


class Management:
    def __init__(
        self,
        target: str | Target,
        *,
        config: Path | None = None,
        client: httpx.Client | None = None,
    ):
        self.target = Target.load(target, config) if isinstance(target, str) else target
        self._owned = client is None
        self._http = client if client is not None else httpx.Client(timeout=30)
        production = self.target.name == "production"
        self.ontology = (_InspectOntology if production else ontology.Client)(
            self.target.ontology, self._http
        )
        self.registrar = (_InspectRegistrar if production else registrar.Client)(
            self.target.registrar, self._http
        )
        self.pipelines = Pipelines(self.ontology)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._owned:
            self._http.close()

    def upload(self, name: str, path: Path, *, request_id: UUID | str):
        return self.ontology.upload_sync_file(
            path.read_bytes(), name=name, filename=path.name, request_id=str(request_id)
        )

    def wait_sync(self, run_id: int, *, timeout: float = 120):
        return wait_for(
            lambda: self.ontology.get_sync_run(run_id=run_id), timeout=timeout
        )

    def review_dataset(
        self, application_id: str, pipeline: str, *, provided: bool = True
    ) -> dict:
        """Return a proposed edit and evaluation. Save the supplied draft separately."""
        review = self.registrar.review_dataset(
            application_id=application_id, pipeline=pipeline, provided=provided
        )
        return review.model_dump(mode="json", exclude_unset=True)

    def compare_pipeline(self, source: "Management", pipeline: str) -> dict:
        """Compare portable managed plans. Never transfer a binding or published data."""
        if (source.target.name, self.target.name) != (
            "dev-local",
            "staging",
        ) or self.target.ontology.rstrip("/") == source.target.ontology.rstrip("/"):
            raise ValueError(
                "Compare independent development and staging installations"
            )
        proposed = source.ontology.inspect_pipeline(pipeline=pipeline)
        if proposed.spec is None or proposed.retired:
            raise ValueError("Choose an active managed pipeline")
        spec = proposed.spec.model_dump(mode="json", exclude_unset=True)
        versions = [
            p.id
            for p in self.ontology.get_pipelines()
            if p.id.partition("@")[0] == spec["name"]
        ]
        latest = max(versions, key=lambda v: int(v.split("@")[-1]), default=None)
        existing = self.ontology.inspect_pipeline(pipeline=latest) if latest else None
        if existing and existing.spec is None:
            raise ValueError("Target name belongs to an installed pipeline")
        before = existing.spec if existing else None
        source_model = source.ontology.get_ontology_model().definition
        target_model = self.ontology.get_ontology_model().definition
        required = required_shapes(source_model, pipeline, proposed.spec)
        expected = shapes(source_model, required)
        actual = shapes(target_model, required)
        return {
            "source": pipeline,
            "target": latest,
            "fingerprint": proposed.fingerprint,
            "inputs": spec["inputs"],
            "missing": sorted(expected.keys() - actual.keys()),
            "model_diff": diff(actual, expected),
            "diff": diff(before, spec),
            "spec": spec,
        }
