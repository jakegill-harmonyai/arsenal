"""Exercise the upgrade on a populated ledger, including failures that need operator attention."""

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import DBAPIError

from src.lib.db.installation import check_worker_schema, prepare_ledger
from src.lib.db.session import get_engine
from src.worker import run_once

DRAFT = "/ontology/drafts/failures_by_site@1"


def legacy_schema():
    with get_engine().begin() as db:
        db.exec_driver_sql("""
            ALTER TABLE ontology_bindings ADD COLUMN customer TEXT NOT NULL DEFAULT 'fleet';
            ALTER TABLE ontology_drafts ADD COLUMN customer TEXT NOT NULL DEFAULT 'fleet';
            ALTER TABLE ontology_drafts DROP CONSTRAINT uq_ontology_drafts_target;
            ALTER TABLE ontology_drafts ADD CONSTRAINT uq_ontology_drafts_target UNIQUE (catalog, customer, pipeline);
            DROP INDEX ix_ontology_bindings_target;
            CREATE INDEX ix_ontology_bindings_target ON ontology_bindings (catalog, customer, pipeline, id);
        """)


def has_scope(table):
    return "customer" in {col["name"] for col in inspect(get_engine()).get_columns(table)}


def test_upgrade_preserves_publications_and_drafts(client, installation, register, submit, binding):
    revision = register()
    submit(revision)
    assert run_once(installation)
    original = client.get("/ontology/publications").json()
    assert len(original) == 1
    draft = client.put(DRAFT, json={"revision": 0, "base_binding_id": revision, "sources": binding["sources"]})
    assert draft.status_code == 200
    legacy_schema()
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(get_engine())
    for _ in range(2):
        prepare_ledger(get_engine(), installation)
        check_worker_schema(get_engine())
        assert client.get("/ontology/publications").json() == original
        assert client.get(DRAFT).json() == draft.json()
        assert not has_scope("ontology_bindings") and not has_scope("ontology_drafts")


@pytest.mark.parametrize("issue", ["mixed", "queue", "source"])
def test_unsafe_upgrade_leaves_legacy_schema_intact(client, installation, register, submit, binding, issue):
    revision = register()
    if issue == "queue":
        submit(revision)
    if issue == "mixed":
        assert client.put(DRAFT, json={"revision": 0, "sources": binding["sources"]}).status_code == 200
    legacy_schema()
    if issue == "mixed":
        with get_engine().begin() as db:
            db.exec_driver_sql("UPDATE ontology_drafts SET customer='other'")
    if issue == "source":
        installation.tables.remove("raw.depots")
    expected = {"mixed": "independent ledgers", "queue": "Drain the run queue", "source": "outside this installation"}
    with pytest.raises((ValueError, DBAPIError), match=expected[issue]):
        prepare_ledger(get_engine(), installation)
    assert has_scope("ontology_bindings") and has_scope("ontology_drafts")
    with get_engine().connect() as db:
        assert db.exec_driver_sql("SELECT customer FROM ontology_bindings").scalar_one() == "fleet"
