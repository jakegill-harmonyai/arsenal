"""Execution, replay, result previews and published outputs."""

from fastmcp.exceptions import ToolError
from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_runtimes() -> list[ontology.RuntimeRead]:
        """List installed execution runtimes and their capabilities."""
        return api.get_runtimes()

    def review_run(*, body: ontology.RunWrite):
        if "kind" not in body.model_fields_set:
            raise ToolError("Specify validation or refresh explicitly")
        return {"body": body}

    @registry.tool("write", review=review_run)
    def append_run(*, body: ontology.RunWrite) -> ontology.RunDetailRead:
        """Submit an explicit validation or refresh against a binding."""
        return api.append_run(body=body)

    @registry.tool("inspect")
    def get_runs(
        *,
        pipeline: str | None = None,
        status: ontology.OntologyRunStatus | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> ontology.Page_RunRead_:
        """Page through runs, optionally filtered by pipeline and status."""
        return api.get_runs(pipeline=pipeline, status=status, limit=limit, cursor=cursor)

    @registry.tool("inspect")
    def get_run(*, run_id: int) -> ontology.RunDetailRead:
        """Inspect execution status and evidence for one run."""
        return api.get_run(run_id=run_id)

    @registry.tool("write")
    def append_replay(*, body: ontology.ReplayWrite, run_id: int) -> ontology.RunDetailRead:
        """Request a replay of a previous run."""
        return api.append_replay(body=body, run_id=run_id)

    @registry.tool("write")
    def amend_run_cancelled(*, run_id: int) -> ontology.RunDetailRead:
        """Request cancellation of a run."""
        return api.amend_run_cancelled(run_id=run_id)

    @registry.tool("inspect")
    def get_run_rows(*, run_id: int, limit: int = 50) -> ontology.RowsRead:
        """Sample output rows from a run."""
        return api.get_run_rows(run_id=run_id, limit=limit)

    @registry.tool("inspect")
    def get_step_rows(*, run_id: int, step: str, limit: int = 25) -> ontology.RowsRead:
        """Sample rows from one transformation step in a run."""
        return api.get_step_rows(run_id=run_id, step=step, limit=limit)

    @registry.tool("inspect")
    def get_publication(*, pipeline: str) -> ontology.RunDetailRead:
        """Inspect the currently published run for a pipeline version."""
        return api.get_publication(pipeline=pipeline)
