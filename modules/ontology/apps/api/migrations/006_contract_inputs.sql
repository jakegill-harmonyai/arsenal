ALTER TABLE ontology_contracts
    ADD COLUMN IF NOT EXISTS requirements jsonb,
    ADD COLUMN IF NOT EXISTS bindings jsonb NOT NULL DEFAULT '[]'::jsonb;
