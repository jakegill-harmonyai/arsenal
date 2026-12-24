"""Sync definitions, deliveries and grouped extractions."""

from industrialize.ontology.management import ontology

from ...registration import ToolRegistry


def register(registry: ToolRegistry, api: ontology.Client) -> None:

    @registry.tool("inspect")
    def get_syncs() -> list[ontology.SyncRead]:
        """List the syncs that land connection resources in raw tables."""
        return api.get_syncs()

    @registry.tool("write")
    def append_sync(*, body: ontology.SyncWrite) -> ontology.SyncRead:
        """Define how a connection resource lands in a raw table."""
        return api.append_sync(body=body)

    @registry.tool("write")
    def append_sync_run(*, body: ontology.SyncRunWrite, name: str) -> ontology.SyncRunRead:
        """Request a new source delivery with a caller-supplied request ID."""
        return api.append_sync_run(body=body, name=name)

    @registry.tool("inspect")
    def get_sync_runs(
        *, sync: str | None = None, before: int | None = None, limit: int = 50
    ) -> list[ontology.SyncRunRead]:
        """Page through deliveries for one sync or the whole installation."""
        return api.get_sync_runs(sync=sync, before=before, limit=limit)

    @registry.tool("inspect")
    def get_sync_run(*, run_id: int) -> ontology.SyncRunRead:
        """Inspect a delivery and its resulting raw snapshot."""
        return api.get_sync_run(run_id=run_id)

    @registry.tool("write")
    def submit_batch(*, body: ontology.BatchWrite, name: str) -> ontology.BatchRead:
        """Deliver one ordered range against a complete, previously landed baseline."""
        return api.submit_batch(body=body, name=name)

    @registry.tool("inspect")
    def get_batches(*, name: str, before: int | None = None, limit: int = 50) -> ontology.BatchHistory:
        """Read the committed cursor independently of queued and failed deliveries."""
        return api.get_batches(name=name, before=before, limit=limit)

    @registry.tool("inspect")
    def get_extraction_groups() -> list[ontology.GroupRead]:
        """List syncs configured for coordinated extraction."""
        return api.get_extraction_groups()

    @registry.tool("write")
    def create_extraction_group(*, body: ontology.GroupWrite) -> ontology.GroupRead:
        """Group syncs that must be extracted together."""
        return api.create_extraction_group(body=body)

    @registry.tool("write")
    def submit_extraction(*, body: ontology.ExtractionWrite, name: str) -> ontology.ExtractionRead:
        """Request a coordinated extraction for a named group."""
        return api.submit_extraction(body=body, name=name)

    @registry.tool("inspect")
    def get_extractions(*, name: str, before: int | None = None, limit: int = 50) -> list[ontology.ExtractionRead]:
        """Page through the extraction history of a group."""
        return api.get_extractions(name=name, before=before, limit=limit)

    @registry.tool("inspect")
    def get_extraction(*, extraction_id: int) -> ontology.ExtractionRead:
        """Inspect one extraction and its member deliveries."""
        return api.get_extraction(extraction_id=extraction_id)
