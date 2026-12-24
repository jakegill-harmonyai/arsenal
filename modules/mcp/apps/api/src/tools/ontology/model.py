"""Active ontology, revision history and application impact."""

from typing import Any

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_ontology_model() -> ontology.ModelRead:
        """Read the active object types, links, interfaces and semantic definitions."""
        return api.get_ontology_model()

    @registry.tool("inspect")
    def get_ontology_revisions(*, limit: int = 50, cursor: str | None = None) -> ontology.Page_RevisionRead_:
        """Page through the history of activated ontology revisions."""
        return api.get_ontology_revisions(limit=limit, cursor=cursor)

    @registry.tool("inspect")
    def get_ontology_revision(*, revision_id: int) -> ontology.ModelRead:
        """Read the definitions and metadata for one ontology revision."""
        return api.get_ontology_revision(revision_id=revision_id)

    @registry.tool("inspect")
    def get_ontology_readiness() -> ontology.ReadinessReport:
        """Trace source freshness, refresh failures and affected application capabilities."""
        return api.get_ontology_readiness()

    @registry.tool("inspect")
    def inspect_application(*, application_id: str) -> dict[str, Any]:
        """Inspect one application's datasets, objects, links and capability status under its Contract."""
        return api.inspect_application(application_id=application_id)
