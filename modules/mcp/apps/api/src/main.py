"""Streamable HTTP endpoint behind the workspace gateway."""

import os

from industrialize.ontology.management import Management, Target

from .server import build_server

target = Target(os.environ["MCP_TARGET"], os.environ["ONTOLOGY_URL"], os.environ["REGISTRAR_URL"])
# AUTH Restrict this endpoint to trusted networks until identity reaches the management APIs.
server = build_server(Management(target), write=os.getenv("INDUSTRIALIZE_MCP_WRITES") == "1")
app = server.http_app(path="/mcp", stateless_http=False, host_origin_protection=True, allowed_hosts=["mcp-api"])
