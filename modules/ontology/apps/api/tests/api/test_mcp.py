"""The HTTP and MCP adapters share one service and its request dependencies."""

import os


def rpc(client, method, **params):
    response = client.post(
        "/mcp/",
        headers={"accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "method": method, "id": 1, "params": params},
    )
    assert response.is_success, response.text
    return response.json()["result"]


def test_tools_use_the_installed_model_and_hide_dependencies(client):
    tools = {t["name"]: t for t in rpc(client, "tools/list")["tools"]}
    assert ("create_pipeline_draft" in tools) == (os.getenv("INDUSTRIALIZE_MCP_WRITES") == "1")
    for tool in tools.values():
        assert tool["_meta"]["access"] in {"inspect", "check", "write"}
        assert not any(
            param in {"session", "request", "service"} or param.endswith("_service") for param in tool["inputSchema"]["properties"]
        )
    model = rpc(client, "tools/call", name="get_ontology_model", arguments={})
    assert model["structuredContent"] == client.get("/ontology/management/model").json()
    missing = rpc(client, "tools/call", name="get_pipeline_draft", arguments={"draft_id": 999})
    response = client.get("/ontology/management/pipeline-drafts/999")
    assert missing["isError"] and response.status_code == 404
    assert missing["structuredContent"] == {"status": 404, "error": response.json()["detail"]}
