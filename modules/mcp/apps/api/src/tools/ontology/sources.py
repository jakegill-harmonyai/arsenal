"""Raw tables, versioned schemas and source coverage."""

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_sources() -> list[str]:
        """List raw tables available to pipeline bindings."""
        return api.get_sources()

    @registry.tool("inspect")
    def get_source(*, table: str, preview_limit: int | None = None) -> ontology.SourceRead:
        """Read a raw schema. Set preview_limit to sample all source columns."""
        return api.get_source(table=table, preview_limit=preview_limit)

    @registry.tool("inspect")
    def list_source_definitions() -> list[ontology.SourceVersionRead]:
        """List the registered source definitions."""
        return api.list_source_definitions()

    @registry.tool("inspect")
    def get_source_definition(*, table: str, version: int | None = None) -> ontology.SourceVersionRead:
        """Read a source definition at a given version or use its latest version."""
        return api.get_source_definition(table=table, version=version)

    @registry.tool("write")
    def save_source_definition(*, body: ontology.SourceWrite, table: str) -> ontology.SourceVersionRead:
        """Save a versioned schema for a raw table."""
        return api.save_source_definition(body=body, table=table)

    @registry.tool("inspect")
    def get_source_coverage(*, table: str) -> ontology.CoverageRead:
        """Inspect the business cutoff and snapshot associated with a source."""
        return api.get_source_coverage(table=table)

    @registry.tool("write")
    def declare_source_coverage(*, body: ontology.CoverageWrite, table: str) -> ontology.CoverageRead:
        """Declare a business cutoff for an exact raw snapshot before submitting a pipeline run."""
        return api.declare_source_coverage(body=body, table=table)
