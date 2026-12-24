"""Compose the workspace endpoint with a single management client and lifespan."""

from contextlib import asynccontextmanager

from fastmcp import FastMCP
from industrialize.ontology.management import Management
from starlette.responses import JSONResponse

from .registration import ToolRegistry
from .tools import ontology, registrar, workspace


def build_server(admin: Management, *, write: bool = False) -> FastMCP:
    @asynccontextmanager
    async def lifespan(server):
        with admin:
            yield {}

    server = FastMCP("Industrialize", lifespan=lifespan, on_duplicate="error", mask_error_details=True)

    @server.custom_route("/health", methods=["GET"])
    async def health(request):
        return JSONResponse({"status": "ok"})

    workspace.register(ToolRegistry(server, admin.target.name, write=write))
    server.mount(ontology.build_server(admin, write=write))
    server.mount(registrar.build_server(admin, write=write))
    return server
