"""Application registrations and declared requirements."""

from industrialize.ontology.management import registrar

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: registrar.Client) -> None:

    @registry.tool("inspect")
    def list_applications() -> list[registrar.ApplicationRead]:
        """List application instances registered in this workspace."""
        return api.list_applications()

    @registry.tool("inspect")
    def get_application(*, application_id: str) -> registrar.ApplicationRead:
        """Read one registration and its declared requirements."""
        return api.get_application(application_id=application_id)

    @registry.tool("write")
    def register_application(*, body: registrar.ApplicationCreate) -> registrar.ApplicationRead:
        """Register an application instance and its requirements."""
        return api.register_application(body=body)

    @registry.tool("write")
    def update_application(*, body: registrar.ApplicationUpdate, application_id: str) -> registrar.ApplicationRead:
        """Update an existing application's registration."""
        return api.update_application(body=body, application_id=application_id)
