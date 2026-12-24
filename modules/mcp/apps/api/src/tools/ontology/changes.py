"""Propose, check and activate changes to the ontology."""

from typing import Literal

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_ontology_changes(
        *, state: Literal["draft", "activated", "discarded"] | None = None, limit: int = 50, cursor: str | None = None
    ) -> ontology.Page_ProposalRead_:
        """Page through ontology change proposals, optionally filtered by state."""
        return api.get_ontology_changes(state=state, limit=limit, cursor=cursor)

    @registry.tool("inspect")
    def get_ontology_change(*, change_id: int) -> ontology.ProposalRead:
        """Read the proposed definitions, base revision and current version of a change."""
        return api.get_ontology_change(change_id=change_id)

    @registry.tool("write")
    def propose_ontology_change(*, body: ontology.Proposal) -> ontology.ProposalRead:
        """Open a change against a base revision for review."""
        return api.propose_ontology_change(body=body)

    @registry.tool("write")
    def replace_ontology_change(*, body: ontology.ReplaceProposal, change_id: int) -> ontology.ProposalRead:
        """Replace a pending proposal using its current version."""
        return api.replace_ontology_change(body=body, change_id=change_id)

    @registry.tool("write")
    def queue_candidates(*, body: ontology.CandidateWrite, change_id: int) -> dict[str, int]:
        """Queue candidate pipeline runs for a proposed ontology change."""
        return api.queue_candidates(body=body, change_id=change_id)

    @registry.tool("check")
    def compare_ontology_change(*, body: ontology.ObjectComparisonRequest, change_id: int) -> ontology.ObjectComparison:
        """Compare live objects with their candidate publication before activation."""
        return api.compare_ontology_change(body=body, change_id=change_id)

    @registry.tool("check")
    def validate_ontology_change(*, body: ontology.Evidence | None = None, change_id: int) -> ontology.Review:
        """Review a proposal with optional candidate evidence before activation."""
        return api.validate_ontology_change(body=body, change_id=change_id)

    @registry.tool("write")
    def activate_ontology_change(*, body: ontology.Activation, change_id: int) -> ontology.RevisionRead:
        """Activate a reviewed proposal with its version, review token and candidate runs."""
        return api.activate_ontology_change(body=body, change_id=change_id)

    @registry.tool("write")
    def discard_ontology_change(*, body: ontology.ChangeVersion, change_id: int) -> ontology.ProposalRead:
        """Discard a proposed change at the specified version."""
        return api.discard_ontology_change(body=body, change_id=change_id)
