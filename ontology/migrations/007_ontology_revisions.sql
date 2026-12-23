-- Legacy runs predate the first recorded ontology revision.
ALTER TABLE ontology_runs ADD COLUMN ontology_revision INTEGER,
    ADD CONSTRAINT fk_ontology_runs_revision FOREIGN KEY (catalog, ontology_revision)
        REFERENCES ontology_revisions (catalog, id);
