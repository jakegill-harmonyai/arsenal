"""Ontology tools mounted on the workspace server."""

from fastmcp import FastMCP
from industrialize.ontology.management import Management

from ...registration import ToolRegistry
from . import bindings, changes, connections, ingestion, model, pipelines, refresh, runs, sources


def build_server(admin: Management, *, write: bool) -> FastMCP:
    server = FastMCP("Ontology", on_duplicate="error", mask_error_details=True)
    registry = ToolRegistry(server, admin.target.name, write=write)
    model.register(registry, admin.ontology)
    changes.register(registry, admin.ontology)
    connections.register(registry, admin.ontology)
    ingestion.register(registry, admin.ontology)
    sources.register(registry, admin.ontology)
    pipelines.register(registry, admin.ontology)
    bindings.register(registry, admin.ontology)
    runs.register(registry, admin.ontology)
    refresh.register(registry, admin.ontology)
    return server
