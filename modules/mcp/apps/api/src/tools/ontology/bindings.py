"""Map source columns to pipeline inputs."""

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_draft(*, pipeline: str) -> ontology.DraftRead:
        """Read the saved source mapping draft for a pipeline version."""
        return api.get_draft(pipeline=pipeline)

    @registry.tool("write")
    def save_draft(*, body: ontology.DraftWrite, pipeline: str) -> ontology.DraftRead:
        """Save a partial source mapping. Use revision zero for the first save."""
        return api.save_draft(body=body, pipeline=pipeline)

    @registry.tool("check")
    def get_binding_validation(*, body: ontology.BindingWrite) -> ontology.BindingValidationRead:
        """Check a proposed source mapping against the pipeline's inputs."""
        return api.get_binding_validation(body=body)

    @registry.tool("check")
    def get_binding_preview(*, body: ontology.BindingPreviewWrite) -> ontology.BindingPreviewRead:
        """Sample a proposed mapping before saving it as a binding."""
        return api.get_binding_preview(body=body)

    @registry.tool("write")
    def append_binding(*, body: ontology.BindingWrite) -> ontology.BindingRead:
        """Save a source mapping as a new pipeline binding."""
        return api.append_binding(body=body)

    @registry.tool("inspect")
    def get_bindings(
        *, pipeline: str | None = None, limit: int = 50, cursor: str | None = None
    ) -> ontology.Page_BindingRead_:
        """Page through registered bindings, optionally filtered by pipeline."""
        return api.get_bindings(pipeline=pipeline, limit=limit, cursor=cursor)

    @registry.tool("inspect")
    def get_binding(*, binding_id: int) -> ontology.BindingRead:
        """Read an existing pipeline binding by ID."""
        return api.get_binding(binding_id=binding_id)
