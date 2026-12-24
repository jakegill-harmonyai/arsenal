"""Run the hosted transport policy against the generated clients and a recording HTTP peer."""

import asyncio
import json
from pathlib import Path
from typing import Any, get_args, get_type_hints

import httpx
import pytest
from fastmcp import Client
from industrialize.ontology.management import Management, Target
from jsonschema import Draft202012Validator

from src.server import build_server
from src.tools import ontology, registrar

ROOT = Path(__file__).resolve().parents[4]
DEV = Target("dev-local", "http://ontology", "http://registrar")


def test_vscode_uses_workspace_endpoint():
    vscode = json.loads((ROOT.parent / ".vscode/mcp.json").read_text())["servers"]
    url = "http://workspace.localhost:8080/mcp"
    assert vscode["industrialize"] == {"type": "http", "url": url}


def test_openapi_exposure_and_arguments():
    methods = {"inspect": {"get"}, "check": {"post"}, "write": {"put", "post", "patch", "delete"}}
    marked = {}
    for module in ("ontology", "registrar"):
        contract = json.loads((ROOT / module / "apps/api/openapi.json").read_text())
        for path, operations in contract["paths"].items():
            for method, op in operations.items():
                if "x-mcp" in op:
                    assert path.startswith(f"/{module}/")
                    assert method in methods[op["x-mcp"]["access"]]
                    assert op["operationId"] not in marked
                    marked[op["operationId"]] = (module, op)

    async def check(environment, write, access):
        target = Target(environment, DEV.ontology, DEV.registrar)
        async with Client(build_server(Management(target), write=write)) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            assert set(tools) == {"inspect_workspace"} | {
                key for key, (_, op) in marked.items() if op["x-mcp"]["access"] in access
            }
            assert "upload_sync_file" not in tools and "get_application_object" not in tools
            for key, tool in tools.items():
                Draft202012Validator.check_schema(tool.inputSchema)
                if key == "inspect_workspace":
                    continue
                service, op = marked[key]
                assert tool.meta["domain"].startswith(service + ".")
                assert tool.meta["access"] == op["x-mcp"]["access"]
                assert tool.annotations.readOnlyHint == (op["x-mcp"]["access"] != "write")
                params = {p["name"]: p for p in op.get("parameters", [])}
                if "requestBody" in op:
                    params["body"] = op["requestBody"]
                fields = tool.inputSchema["properties"]
                assert set(fields) == set(params)
                for name, param in params.items():
                    if not param.get("required"):
                        assert fields[name].get("default") == param.get("schema", {}).get("default"), key
                assert set(tool.inputSchema.get("required", [])) == {k for k, v in params.items() if v.get("required")}

    asyncio.run(check("dev-local", False, {"inspect", "check"}))
    asyncio.run(check("staging", True, {"inspect", "check", "write"}))
    asyncio.run(check("production", False, {"inspect"}))
    with Management(Target("production", DEV.ontology, DEV.registrar)) as admin, pytest.raises(PermissionError):
        build_server(admin, write=True)


def test_domain_tools_match_their_own_sdk_types():
    async def check(admin):
        names = {"inspect_workspace"}
        for domain, api in ((ontology, admin.ontology), (registrar, admin.registrar)):
            for tool in await domain.build_server(admin, write=True).list_tools():
                assert tool.name not in names
                names.add(tool.name)
                sdk = get_type_hints(getattr(api, tool.name))
                hints = get_type_hints(tool.fn)
                assert hints.keys() == sdk.keys(), tool.name
                for name, value in hints.items():
                    # SDK callers can also pass plain dictionaries. MCP requires the typed request.
                    if name == "body":
                        assert value | dict[str, Any] == sdk[name], tool.name
                    elif name != "return" and type(None) in get_args(sdk[name]):
                        # The client can omit a query parameter that the tool defaults explicitly.
                        assert value | None == sdk[name], tool.name
                    else:
                        assert value == sdk[name], tool.name

    with Management(DEV) as admin:
        asyncio.run(check(admin))


def test_dispatch_preserves_http_errors_and_does_not_retry():
    requests = []

    def respond(request):
        requests.append((request.method, str(request.url)))
        if request.url.host == "registrar":
            return httpx.Response(200, json=[])
        return httpx.Response(409, json={"detail": "Version changed"})

    async def exercise(admin):
        async with Client(build_server(admin)) as client:
            listing = await client.call_tool("list_applications", {})
            assert listing.structured_content == {"operation": "list_applications", "result": [], "target": "dev-local"}
            conflict = await client.call_tool_mcp("validate_pipeline_draft", {"draft_id": 11})
            assert conflict.isError and conflict.structuredContent == {"status": 409, "error": "Version changed"}
            denied = await client.call_tool_mcp("create_connection", {"body": {"name": "incoming"}})
            assert denied.isError

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        asyncio.run(exercise(Management(DEV, client=http)))
    assert requests == [
        ("GET", "http://registrar/registrar/applications"),
        ("POST", "http://ontology/ontology/management/pipeline-drafts/11/validate"),
    ]


def test_missing_confirmation_cannot_write():
    async def exercise(admin):
        async with Client(build_server(admin, write=True)) as client:
            response = await client.call_tool_mcp("create_connection", {"body": {"name": "incoming"}})
            assert response.isError

    sent = []
    with httpx.Client(transport=httpx.MockTransport(sent.append)) as http:
        asyncio.run(exercise(Management(DEV, client=http)))
    assert not sent
