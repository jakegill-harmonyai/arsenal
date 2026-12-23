"""Shared implementation copied into each independently installable client."""

from functools import lru_cache
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, TypeAdapter


class Conflict(httpx.HTTPStatusError):
    """A proposal, revision or retained result no longer matches the request."""


class InvalidRequest(httpx.HTTPStatusError):
    """The API rejected a request. Inspect response.json() for field diagnostics."""


def segment(value: object) -> str:
    name = str(value)
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("Expected a single nonempty path segment")
    return quote(name, safe="@")


def endpoint(url: str) -> str:
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError(
            "Expected an HTTP service URL without credentials, query or fragment"
        )
    return url.rstrip("/")


@lru_cache(maxsize=256)
def _adapter(schema):
    return TypeAdapter(schema)


class Transport:
    def __init__(self, url: str, http: httpx.Client):
        self.url = endpoint(url)
        self.http = http

    def request(self, method, path, params, result, body=None):
        options = {}
        if isinstance(body, bytes):
            options.update(
                content=body, headers={"Content-Type": "application/octet-stream"}
            )
        elif body is not None:
            options["json"] = (
                body.model_dump(mode="json", by_alias=True, exclude_unset=True)
                if isinstance(body, BaseModel)
                else body
            )
        response = self.http.request(
            method,
            self.url + path,
            params={k: v for k, v in params.items() if v is not None},
            follow_redirects=False,
            **options,
        )
        error = {409: Conflict, 422: InvalidRequest}.get(response.status_code)
        if error:
            raise error(
                f"Request rejected ({response.status_code})",
                request=response.request,
                response=response,
            )
        response.raise_for_status()
        if result is httpx.Response:
            return response
        if result is not None:
            return _adapter(result).validate_json(response.content)
