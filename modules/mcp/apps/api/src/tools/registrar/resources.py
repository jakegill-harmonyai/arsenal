"""Publications available for application inputs."""

from industrialize.ontology.management import registrar

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: registrar.Client) -> None:

    @registry.tool("inspect")
    def list_resources() -> list[registrar.PublishedResource]:
        """List published resources that can satisfy application inputs."""
        return api.list_resources()

    @registry.tool("check")
    def preview_resource(*, body: registrar.PreviewRequest) -> registrar.Preview:
        """Preview a published resource before assigning it to an application."""
        return api.preview_resource(body=body)
