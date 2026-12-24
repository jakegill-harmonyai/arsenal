def test_service_has_no_mcp_transport(client):
    assert client.post("/mcp/", json={}).status_code == 404
    assert client.post("/mcp", json={}).status_code == 404
