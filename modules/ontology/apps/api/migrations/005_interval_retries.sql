-- Existing queued requests remain immediately eligible. No synthetic slots or runs.
ALTER TABLE ontology_runs ADD COLUMN IF NOT EXISTS retry_at timestamptz;
ALTER TABLE ontology_refresh_decisions
    ADD COLUMN IF NOT EXISTS scheduled_for timestamptz,
    ADD COLUMN IF NOT EXISTS slot_status text;

CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_slot
    ON ontology_refresh_decisions (catalog, pipeline, revision, scheduled_for)
    WHERE scheduled_for IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_refresh_interval
    ON ontology_refresh_policies (catalog, next_check, pipeline)
    WHERE enabled AND mode = 'interval';
