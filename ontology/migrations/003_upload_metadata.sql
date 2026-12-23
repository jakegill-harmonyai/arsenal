-- Earlier file receipts only recorded the digest.
ALTER TABLE ontology_sync_runs
    ADD COLUMN IF NOT EXISTS file_name text,
    ADD COLUMN IF NOT EXISTS file_size integer;
