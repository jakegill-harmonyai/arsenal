"""A small HTTP adapter. The spoke's Ontology owns resource availability and Contract validation."""

from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException, Request
from fastmcp.dependencies import Depends as Inject
from fastmcp.server.dependencies import get_http_request
from pydantic import BaseModel, TypeAdapter, ValidationError

from src.schemas.contract import ContractRead, ContractWrite, Preview, PreviewRequest, PublishedResource
from src.schemas.inputs import InputEvaluation


class _Rows(BaseModel):
    rows: list[dict[str, Any]]
    truncated: bool


class _LinkedObject(BaseModel):
    ref: str
    label: str
    properties: dict[str, Any]


class _Links(BaseModel):
    items: list[_LinkedObject]
    has_more: bool


def segment(value: str) -> str:
    if not value or "/" in value or value in {".", ".."}:
        raise HTTPException(422, "Invalid resource path segment")
    return quote(value, safe="@")


class OntologyService:
    def __init__(self, client: httpx.Client):
        self.client = client

    def _request(self, method: str, path: str, response_type: Any, body: dict | None = None):
        try:
            response = self.client.request(method, path, json=body)
            if response.status_code in {400, 404, 409, 422}:
                detail = TypeAdapter(dict).validate_json(response.content).get("detail")
                if response.status_code == 404 and detail == "Not Found":
                    raise HTTPException(502, "The installed Ontology API does not support this operation")
                raise HTTPException(response.status_code, detail or "Ontology rejected this request")
            response.raise_for_status()
            return TypeAdapter(response_type).validate_json(response.content)
        except httpx.RequestError as error:
            raise HTTPException(503, "Cannot reach Ontology. Check the service and try again.") from error
        except (httpx.HTTPStatusError, ValidationError, ValueError) as error:
            raise HTTPException(502, "Unexpected response from Ontology") from error

    def resources(self) -> list[PublishedResource]:
        return self._request("GET", "contract-resources", list[PublishedResource])

    def contracts(self) -> list[ContractRead]:
        return self._request("GET", "contracts", list[ContractRead])

    def contract(self, application_id: UUID) -> ContractRead | None:
        return self._request("GET", f"contracts/{application_id}", ContractRead | None)

    def evaluate(self, body: ContractWrite) -> InputEvaluation:
        return self._request("POST", "contracts/evaluate", InputEvaluation, body.model_dump())

    def save(self, application_id: UUID, body: ContractWrite) -> ContractRead:
        return self._request("PUT", f"contracts/{application_id}", ContractRead, body.model_dump(exclude_unset=True))

    def preview(self, body: PreviewRequest) -> Preview:
        """Build requests from published metadata only. No caller-provided URLs or SQL."""
        resource = next((r for r in self.resources() if r.kind == body.kind and r.name == body.name), None)
        if resource is None:
            raise HTTPException(404, "Resource is no longer published")
        if body.kind == "link":
            origin = resource.target if body.reverse else resource.source
            role = resource.reverse if body.reverse else resource.forward
            if not body.ref or not origin or not role:
                raise HTTPException(422, "Provide the starting object reference")
            path = f"objects/{segment(origin)}/{segment(body.ref)}/links/{segment(role)}?limit=100"
            page = self._request("GET", path, _Links)
            return Preview(
                rows=[{**item.properties, "ref": item.ref, "label": item.label} for item in page.items],
                truncated=page.has_more,
                example=f"GET /ontology/{path}",
            )
        path = f"publications/{segment(resource.pipeline)}/query"
        rows = self._request("POST", path, _Rows, {"limit": 10})
        return Preview(rows=rows.rows, truncated=rows.truncated, example=f'POST /ontology/{path}\n{{"limit": 10}}')


def get_ontology(request: Annotated[Request, Inject(get_http_request)]) -> OntologyService:
    return OntologyService(request.app.state.ontology)


OntologyDep = Annotated[OntologyService, Depends(get_ontology), Inject(get_ontology)]
