"""Application input bindings, review and approval."""

from industrialize.ontology.management import registrar

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: registrar.Client) -> None:

    @registry.tool("inspect")
    def list_contracts() -> list[registrar.ContractRead]:
        """List the saved Contracts for registered applications."""
        return api.list_contracts()

    @registry.tool("inspect")
    def get_contract(*, application_id: str) -> registrar.ContractRead | None:
        """Read the saved Contract for one application, if present."""
        return api.get_contract(application_id=application_id)

    @registry.tool("check")
    def evaluate_inputs(*, body: registrar.ContractWrite) -> registrar.InputEvaluation:
        """Check which application requirements the proposed input assignments satisfy."""
        return api.evaluate_inputs(body=body)

    @registry.tool("check")
    def review_contract(*, body: registrar.ContractWrite, application_id: str) -> registrar.ContractReview:
        """Compare the proposed Contract with the saved revision and evaluate all capabilities."""
        return api.review_contract(body=body, application_id=application_id)

    @registry.tool("check")
    def review_dataset(*, application_id: str, pipeline: str, provided: bool = True) -> registrar.ContractReview:
        """Propose one dataset selection while retaining other assignments. Review before save_contract."""
        return api.review_dataset(application_id=application_id, pipeline=pipeline, provided=provided)

    @registry.tool("write", review=api.review_contract)
    def save_contract(*, body: registrar.ContractWrite, application_id: str) -> registrar.ContractRead:
        """Save a reviewed replacement with its expected revision."""
        return api.save_contract(body=body, application_id=application_id)
