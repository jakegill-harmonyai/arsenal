-- Preserve the distinction between refreshes and replays in existing run history

BEGIN;
ALTER TABLE ontology_runs ADD COLUMN kind varchar(10);
UPDATE ontology_runs SET kind = CASE WHEN replay_of IS NULL THEN 'refresh' ELSE 'replay' END;
ALTER TABLE ontology_runs
    ALTER COLUMN kind SET NOT NULL,
    ADD CONSTRAINT ck_ontology_runs_ontology_run_kind CHECK (kind IN ('refresh', 'validation', 'replay')),
    ADD CONSTRAINT ck_ontology_runs_run_replay CHECK ((kind = 'replay') = (replay_of IS NOT NULL));
COMMIT;
