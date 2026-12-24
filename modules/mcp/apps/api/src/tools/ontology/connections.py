"""Installed connectors, connection profiles and approved resources."""

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_connectors() -> list[ontology.ConnectorRead]:
        """List the connector implementations available in this installation."""
        return api.get_connectors()

    @registry.tool("inspect")
    def get_connections() -> list[ontology.ConnectionRead]:
        """List configured connections available to ingestion."""
        return api.get_connections()

    @registry.tool("inspect")
    def get_connection_resources(*, name: str) -> list[ontology.ResourceRead]:
        """List readable resources registered on a connection."""
        return api.get_connection_resources(name=name)

    @registry.tool("inspect")
    def list_profiles() -> list[ontology.ProfileRead]:
        """List installed connection profiles that can back managed connections."""
        return api.list_profiles()

    @registry.tool("inspect")
    def discover_relations(*, profile: str) -> list[str]:
        """Discover readable relations for an installed database profile."""
        return api.discover_relations(profile=profile)

    @registry.tool("inspect")
    def list_managed_connections() -> list[ontology.ManagedConnection]:
        """Inspect managed connections and their registered resources."""
        return api.list_managed_connections()

    @registry.tool("write")
    def create_connection(*, body: ontology.ConnectionWrite) -> ontology.ManagedConnection:
        """Create a managed connection using an installed profile."""
        return api.create_connection(body=body)

    @registry.tool("write")
    def register_resource(*, body: ontology.FileWrite | ontology.RelationWrite, name: str) -> ontology.ManagedResource:
        """Register a file or database relation on a managed connection."""
        return api.register_resource(body=body, name=name)

    @registry.tool("write")
    def retire_resource(*, body: ontology.ChangeVersion, name: str, resource: str) -> ontology.ManagedResource:
        """Retire a connection resource at its current version."""
        return api.retire_resource(body=body, name=name, resource=resource)
