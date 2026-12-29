-- A sync can read only the rows its source added, from a chosen first day.
ALTER TABLE ontology_syncs ADD COLUMN cursor VARCHAR, ADD COLUMN since JSONB;
ALTER TABLE ontology_sync_runs ADD COLUMN reload BOOLEAN NOT NULL DEFAULT false;
