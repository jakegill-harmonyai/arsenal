-- Runs of a pipeline's own image record the values chosen for them and a few rows of each step.
ALTER TABLE ontology_runs ADD COLUMN parameters JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE ontology_run_steps ADD COLUMN sample JSONB;
