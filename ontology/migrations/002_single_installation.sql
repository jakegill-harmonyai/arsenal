-- The API holds the ledger lock and runs this upgrade in one transaction.
DO $$
BEGIN
    IF (SELECT count(*) FROM (
        SELECT customer FROM ontology_bindings
        UNION
        SELECT customer FROM ontology_drafts
    ) AS scopes) > 1 THEN
        RAISE EXCEPTION 'Separate the environments into independent ledgers before upgrading';
    END IF;
    IF EXISTS (SELECT 1 FROM ontology_runs WHERE status IN ('queued', 'running')) THEN
        RAISE EXCEPTION 'Drain the run queue before upgrading the ledger';
    END IF;
END $$;

ALTER TABLE ontology_drafts DROP CONSTRAINT uq_ontology_drafts_target;
ALTER TABLE ontology_drafts DROP COLUMN customer;
ALTER TABLE ontology_drafts ADD CONSTRAINT uq_ontology_drafts_target UNIQUE (catalog, pipeline);
DROP INDEX ix_ontology_bindings_target;
ALTER TABLE ontology_bindings DROP COLUMN customer;
CREATE INDEX ix_ontology_bindings_target ON ontology_bindings (catalog, pipeline, id);
