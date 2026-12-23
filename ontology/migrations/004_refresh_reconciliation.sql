-- next_due is the interval slot. next_check only distributes on-change assessments.
ALTER TABLE ontology_refresh_policies
    ADD COLUMN IF NOT EXISTS next_check timestamptz NOT NULL DEFAULT now();

CREATE INDEX IF NOT EXISTS ix_refresh_on_change
    ON ontology_refresh_policies (catalog, next_check, pipeline)
    WHERE enabled AND mode = 'on_change';

ALTER TABLE ontology_refresh_decisions
    ADD COLUMN IF NOT EXISTS run_id integer REFERENCES ontology_runs(id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_decision_run
    ON ontology_refresh_decisions (run_id) WHERE run_id IS NOT NULL;
