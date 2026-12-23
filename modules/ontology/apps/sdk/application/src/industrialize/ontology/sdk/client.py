"""An installation-scoped HTTP client. Publication handles retain identifiers only."""

import os
from collections.abc import Mapping
from types import TracebackType
from typing import Self, Unpack
from uuid import UUID

import httpx

from . import _api
from ._transport import endpoint, segment
from .models import Dataset, Extract, LinkedObjects, LinkType, Object, Query, Rows, Selection


def application_url(base_url: str | None, application_id: str | UUID | None) -> str:
    """Accept a bound application URL or resolve the deployment's service and UUID."""
    url = endpoint(base_url or os.environ.get("ONTOLOGY_URL", ""))
    if "/applications/" in url:
        if application_id is not None:
            raise ValueError("Do not supply two application IDs")
        url, application_id = url.rsplit("/applications/", 1)
    try:
        instance = UUID(str(application_id if application_id is not None else os.environ.get("ONTOLOGY_APPLICATION_ID", "")))
    except ValueError as exc:
        raise ValueError("Configure ONTOLOGY_APPLICATION_ID with the Registrar UUID") from exc
    return f"{url}/applications/{instance}"


class Inputs:
    """Use the capability aliases supplied by the application's Contract."""

    def __init__(self, api: _api.Client):
        self._api = api

    def capabilities(self) -> list[_api.CapabilityStatus]:
        return self._api.list_application_inputs()

    def get_object(self, alias: str, ref: str) -> Object:
        return self._api.get_input_object(alias=alias, ref=ref)

    def linked_objects(self, alias: str, ref: str, *, reverse: bool = False, limit: int = 50, cursor: str | None = None) -> LinkedObjects:
        return self._api.get_input_links(alias=alias, ref=ref, reverse=reverse, limit=limit, cursor=cursor)

    def publication(self, alias: str, *, run_id: int | None = None) -> "Publication":
        return Publication(self._api, alias, run_id)


class Ontology:
    """One application instance per client. An injected HTTP client belongs to the caller."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        application_id: str | UUID | None = None,
        client: httpx.Client | None = None,
        timeout: float = 30,
    ):
        self._connect(application_url(base_url, application_id), client, timeout)

    def _connect(self, url: str, client: httpx.Client | None, timeout: float) -> None:
        self._owned = client is None
        self._http = client if client is not None else httpx.Client(timeout=timeout)
        self._api = _api.Client(url, self._http)
        self.inputs = Inputs(self._api)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        if self._owned:
            self._http.close()

    def datasets(self) -> list[Dataset]:
        return self._api.list_application_datasets()

    def publication(self, pipeline: str, *, run_id: int | None = None) -> "Publication":
        return Publication(self._api, pipeline, run_id)

    def object_types(self) -> dict[str, _api.ObjectType]:
        return self._api.list_application_object_types()

    def get_object(self, object_type: str, ref: str) -> Object:
        return self._api.get_application_object(object_type=object_type, ref=ref)

    def related_object(self, object_type: str, ref: str, relationship: str) -> Object:
        return self._api.get_application_relationship(object_type=object_type, ref=ref, relationship=relationship)

    def link_types(self) -> list[LinkType]:
        return self._api.list_application_link_types()

    def linked_objects(self, object_type: str, ref: str, role: str, *, limit: int = 50, cursor: str | None = None) -> LinkedObjects:
        return self._api.get_application_links(object_type=object_type, ref=ref, role=role, limit=limit, cursor=cursor)


class Publication:
    def __init__(self, api: _api.Client, pipeline: str, run_id: int | None):
        segment(pipeline)
        self._api = api
        self._pipeline = pipeline
        self._run_id = run_id

    def _body(self, params: Mapping[str, object]) -> dict:
        payload = dict(params)
        if self._run_id is not None:
            payload["run_id"] = self._run_id
        return payload

    def _check_run(self, run_id: int) -> None:
        if self._run_id is not None and self._run_id != run_id:
            raise ValueError("Ontology returned a different publication run")

    def query(self, **params: Unpack[Query]) -> Rows:
        result = Rows.model_validate(self._api.query_application_dataset(self._body(params), pipeline=self._pipeline).model_dump())
        self._check_run(result.run_id)
        return result

    def batch(self, queries: dict[str, Query]) -> dict[str, Rows]:
        payload = self._api.batch_application_dataset(self._body({"queries": queries}), pipeline=self._pipeline)
        results = {name: Rows.model_validate(value.model_dump()) for name, value in payload.items()}
        runs = {result.run_id for result in results.values()}
        if queries.keys() != results.keys() or len(runs) != 1:
            raise ValueError("Incomplete dashboard or mixed publication runs")
        self._check_run(runs.pop())
        return results

    def extract(self, **params: Unpack[Selection]) -> Extract:
        """Read one complete in-memory Arrow table. Requires the optional arrow extra."""
        import pyarrow as pa

        response = self._api.extract_application_dataset(self._body(params), pipeline=self._pipeline)
        run_id = int(response.headers["X-Ontology-Run-Id"])
        self._check_run(run_id)
        with pa.ipc.open_stream(response.content) as stream:
            return Extract(run_id, response.headers["X-Ontology-Snapshot-Id"], stream.read_all())
