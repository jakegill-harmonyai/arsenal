"""Registrar tools mounted on the workspace server."""

from fastmcp import FastMCP
from industrialize.ontology.management import Management

from ...registration import ToolRegistry
from . import applications, contracts, resources


def build_server(admin: Management, *, write: bool) -> FastMCP:
    server = FastMCP("Registrar", on_duplicate="error", mask_error_details=True)
    registry = ToolRegistry(server, admin.target.name, write=write)
    applications.register(registry, admin.registrar)
    contracts.register(registry, admin.registrar)
    resources.register(registry, admin.registrar)
    return server
