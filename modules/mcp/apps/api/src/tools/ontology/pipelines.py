"""Pipeline definitions and their editable drafts."""

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_pipelines() -> list[ontology.PipelineDefinition]:
        """List installed pipeline definitions and their declared inputs."""
        return api.get_pipelines()

    @registry.tool("inspect")
    def inspect_pipeline(*, pipeline: str) -> ontology.PipelineRead:
        """Read the definition and lifecycle state of a pipeline version."""
        return api.inspect_pipeline(pipeline=pipeline)

    @registry.tool("inspect")
    def get_pipeline_drafts(*, before: int | None = None, limit: int = 50) -> list[ontology.PipelineDraftRead]:
        """Page through pipeline definition drafts."""
        return api.get_pipeline_drafts(before=before, limit=limit)

    @registry.tool("inspect")
    def get_pipeline_draft(*, draft_id: int) -> ontology.PipelineDraftRead:
        """Read a pipeline draft and its version before editing."""
        return api.get_pipeline_draft(draft_id=draft_id)

    @registry.tool("write")
    def create_pipeline_draft(*, body: ontology.PipelineSpec) -> ontology.PipelineDraftRead:
        """Start a draft from a typed pipeline specification."""
        return api.create_pipeline_draft(body=body)

    @registry.tool("write")
    def edit_pipeline_draft(*, body: ontology.PipelineDraftEdit, draft_id: int) -> ontology.PipelineDraftRead:
        """Update a pipeline draft at its current version."""
        return api.edit_pipeline_draft(body=body, draft_id=draft_id)

    @registry.tool("check")
    def validate_pipeline_draft(*, draft_id: int) -> ontology.PipelineCheck:
        """Check a draft and inspect the proposed output before finalizing."""
        return api.validate_pipeline_draft(draft_id=draft_id)

    def review_finalization(*, body: ontology.PipelineFinalization, draft_id: int):
        draft = api.get_pipeline_draft(draft_id=draft_id)
        return {"body": body, "draft_id": draft_id, "pipeline": draft.spec.name}

    @registry.tool("write", review=review_finalization)
    def finalize_pipeline_draft(*, body: ontology.PipelineFinalization, draft_id: int) -> ontology.PipelineDraftRead:
        """Finalize a checked draft as a pipeline version."""
        return api.finalize_pipeline_draft(body=body, draft_id=draft_id)

    @registry.tool("write")
    def discard_pipeline_draft(*, body: ontology.ChangeVersion, draft_id: int) -> ontology.PipelineDraftRead:
        """Discard a pipeline draft at the specified version."""
        return api.discard_pipeline_draft(body=body, draft_id=draft_id)

    @registry.tool("write")
    def retire_pipeline(*, pipeline: str) -> ontology.PipelineRead:
        """Retire a specific pipeline version."""
        return api.retire_pipeline(pipeline=pipeline)
