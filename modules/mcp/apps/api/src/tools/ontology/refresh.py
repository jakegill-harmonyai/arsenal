"""Refresh policies, readiness and automatic run decisions."""

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_refresh_policies() -> list[ontology.RefreshPolicyStatus]:
        """Read configured selections and live readiness. Unconfigured pipelines are manual."""
        return api.get_refresh_policies()

    @registry.tool("check")
    def preview_refresh_policy(*, body: ontology.RefreshPreview) -> list[ontology.RefreshDecision]:
        """Explain actual or hypothetical input changes without registering a policy or submitting a run."""
        return api.preview_refresh_policy(body=body)

    @registry.tool("write")
    def amend_refresh_policy(*, body: ontology.RefreshPolicyWrite, pipeline: str) -> ontology.RefreshPolicyStatus:
        """Select, pause or resume a binding for automatic refresh."""
        return api.amend_refresh_policy(body=body, pipeline=pipeline)

    @registry.tool("inspect")
    def get_refresh_decisions(
        *, pipeline: str | None = None, limit: int = 50, cursor: str | None = None
    ) -> ontology.Page_RefreshDecisionRead_:
        """Read policy changes, readiness transitions and automatic submissions with their original inputs."""
        return api.get_refresh_decisions(pipeline=pipeline, limit=limit, cursor=cursor)
