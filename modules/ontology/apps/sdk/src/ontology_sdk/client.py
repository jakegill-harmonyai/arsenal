'''An installation-scoped HTTP client. Publication handles retain identifiers only.'''

from collections.abc import Mapping
from types import TracebackType
from typing import Self, Unpack
from urllib.parse import quote

import httpx

from .models import Dataset, Extract, LinkedObjects, LinkType, Object, Query, Rows, Selection


def _segment(value: str) -> str:
    if not value or value in {".", ".."} or "/" in value:
        raise ValueError("Expected a single nonempty path segment")
    return quote(value, safe="@")


class Ontology:
    '''Reuse a client across requests. An injected HTTP client belongs to its caller.'''

    def __init__(self, base_url: str, *, client: httpx.Client | None = None, timeout: float = 30):
        self._base = base_url.rstrip("/") + "/ontology"
        self._owned = client is None
        self._http = client if client is not None else httpx.Client(timeout=timeout)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        if self._owned:
            self._http.close()

    def datasets(self) -> list[Dataset]:
        response = self._http.get(f"{self._base}/publications")
        response.raise_for_status()
        return [Dataset.model_validate(item) for item in response.json()]

    def publication(self, pipeline: str, *, run_id: int | None = None) -> "Publication":
        '''Omit run_id for the current publication on each call. Supply it for repeatable reads.'''
        url = f"{self._base}/publications/{_segment(pipeline)}"
        return Publication(self._http, url, run_id)

    def get_object(self, object_type: str, ref: str) -> Object:
        response = self._http.get(self._object_url(object_type, ref))
        response.raise_for_status()
        return Object.model_validate(response.json())

    def related_object(self, object_type: str, ref: str, relationship: str) -> Object:
        response = self._http.get(f"{self._object_url(object_type, ref)}/relationships/{_segment(relationship)}")
        response.raise_for_status()
        return Object.model_validate(response.json())

    def link_types(self) -> list[LinkType]:
        response = self._http.get(f"{self._base}/link-types")
        response.raise_for_status()
        return [LinkType.model_validate(item) for item in response.json()]

    def linked_objects(self, object_type: str, ref: str, role: str, *, limit: int = 50, cursor: str | None = None) -> LinkedObjects:
        '''Follow one role in either direction. Pass next_cursor to continue the same traversal.'''
        params: dict[str, int | str] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        response = self._http.get(f"{self._object_url(object_type, ref)}/links/{_segment(role)}", params=params)
        response.raise_for_status()
        return LinkedObjects.model_validate(response.json())

    def _object_url(self, object_type: str, ref: str) -> str:
        return f"{self._base}/objects/{_segment(object_type)}/{_segment(ref)}"


class Publication:
    '''A single versioned dataset, optionally pinned to a successful refresh.'''

    def __init__(self, client: httpx.Client, url: str, run_id: int | None):
        self._http = client
        self._url = url
        self._run_id = run_id

    def _post(self, operation: str, params: Mapping[str, object]) -> httpx.Response:
        payload = dict(params)
        if self._run_id is not None:
            payload["run_id"] = self._run_id
        response = self._http.post(f"{self._url}/{operation}", json=payload)
        response.raise_for_status()
        return response

    def _check_run(self, run_id: int) -> None:
        if self._run_id is not None and self._run_id != run_id:
            raise ValueError("Ontology returned a different publication run")

    def query(self, **params: Unpack[Query]) -> Rows:
        result = Rows.model_validate_json(self._post("query", params).content)
        self._check_run(result.run_id)
        return result

    def batch(self, queries: dict[str, Query]) -> dict[str, Rows]:
        payload = self._post("batch", {"queries": queries}).json()
        results = {name: Rows.model_validate(value) for name, value in payload.items()}
        runs = {result.run_id for result in results.values()}
        if queries.keys() != results.keys() or len(runs) != 1:
            raise ValueError("Incomplete dashboard or mixed publication runs")
        self._check_run(runs.pop())
        return results

    def extract(self, **params: Unpack[Selection]) -> Extract:
        '''Read one complete in-memory Arrow table. Requires the optional arrow extra.'''
        import pyarrow as pa

        response = self._post("extract", params)
        run_id = int(response.headers["X-Ontology-Run-Id"])
        self._check_run(run_id)
        with pa.ipc.open_stream(response.content) as stream:
            return Extract(run_id, response.headers["X-Ontology-Snapshot-Id"], stream.read_all())
