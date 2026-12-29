"""Prepare an installation without combining unrelated publication histories."""

from pathlib import Path

from sqlalchemy import Connection, Engine, inspect, select
from sqlalchemy.orm import Session

from src.lib.db.base import Base
from src.lib.installation import Installation
from src.models.ontology.answers import ModelAnswer
from src.models.ontology.model import OntologyRefreshDecision, OntologyRefreshPolicy, OntologyRun, OntologySync
from src.services.ontology.management.store import bootstrap, installed


def _legacy_schema(connection: Connection) -> bool:
    return any(column["name"] == "customer" for column in inspect(connection).get_columns("ontology_bindings"))


def _upload_metadata_missing(connection: Connection) -> bool:
    return not {"file_name", "file_size"}.issubset(column["name"] for column in inspect(connection).get_columns("ontology_sync_runs"))


def _refresh_columns_missing(connection: Connection) -> bool:
    schema = inspect(connection)
    return any(
        field not in {column["name"] for column in schema.get_columns(model.__tablename__)}
        for model, field in [(OntologyRefreshPolicy, "next_check"), (OntologyRefreshDecision, "run_id")]
    )


def _schedule_columns_missing(connection: Connection) -> bool:
    schema = inspect(connection)
    runs = {column["name"] for column in schema.get_columns(OntologyRun.__tablename__)}
    decisions = {column["name"] for column in schema.get_columns(OntologyRefreshDecision.__tablename__)}
    return "retry_at" not in runs or not {"scheduled_for", "slot_status"}.issubset(decisions)


def _image_columns_missing(connection: Connection) -> bool:
    return "parameters" not in {column["name"] for column in inspect(connection).get_columns(OntologyRun.__tablename__)}


def _cursor_columns_missing(connection: Connection) -> bool:
    return "cursor" not in {column["name"] for column in inspect(connection).get_columns(OntologySync.__tablename__)}


def check_worker_schema(engine: Engine) -> None:
    """A new worker must never claim work from a shared legacy queue."""
    with engine.connect() as connection:
        required = {
            "ontology_bindings",
            "ontology_active_revisions",
            "ontology_pipeline_versions",
            "ontology_publication_selections",
            "ontology_candidates",
            "ontology_candidate_rules",
            "ontology_value_types",
            "ontology_source_versions",
            "ontology_source_coverage",
            "ontology_sync_coverage",
            "ontology_run_sources",
            "ontology_pipeline_units",
            "ontology_resource_versions",
            "ontology_sync_runs",
            "ontology_extraction_groups",
            "ontology_extraction_members",
            "ontology_extractions",
            "ontology_change_batches",
            "ontology_partial_refreshes",
            "ontology_run_steps",
            ModelAnswer.__tablename__,
            "ontology_object_interfaces",
            "ontology_extraction_parts",
            OntologyRun.__tablename__,
            OntologyRefreshPolicy.__tablename__,
            OntologyRefreshDecision.__tablename__,
        }
        if (
            not required.issubset(inspect(connection).get_table_names())
            or "ontology_revision" not in {c["name"] for c in inspect(connection).get_columns("ontology_runs")}
            or _legacy_schema(connection)
            or _upload_metadata_missing(connection)
            or _refresh_columns_missing(connection)
            or _schedule_columns_missing(connection)
            or _image_columns_missing(connection)
            or _cursor_columns_missing(connection)
        ):
            raise RuntimeError("Start the upgraded API before starting the worker")


def prepare_ledger(engine: Engine, installation: Installation) -> None:
    """Migrate the former shared schema only when all records fit this installation."""
    with engine.begin() as connection:
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext(current_schema()), hashtext('ontology-schema'))")
        # New policy and decision tables start empty, even when the ledger already has publications.
        Base.metadata.create_all(connection)
        if _upload_metadata_missing(connection):
            migration = Path(__file__).resolve().parents[3] / "migrations/003_upload_metadata.sql"
            connection.exec_driver_sql(migration.read_text())
        if _refresh_columns_missing(connection):
            migration = Path(__file__).resolve().parents[3] / "migrations/004_refresh_reconciliation.sql"
            connection.exec_driver_sql(migration.read_text())
        if _schedule_columns_missing(connection):
            migration = Path(__file__).resolve().parents[3] / "migrations/005_interval_retries.sql"
            connection.exec_driver_sql(migration.read_text())
        columns = {c["name"] for c in inspect(connection).get_columns("ontology_contracts")}
        if not {"requirements", "bindings"}.issubset(columns):
            migration = Path(__file__).resolve().parents[3] / "migrations/006_contract_inputs.sql"
            connection.exec_driver_sql(migration.read_text())
        if "ontology_revision" not in {c["name"] for c in inspect(connection).get_columns("ontology_runs")}:
            migration = Path(__file__).resolve().parents[3] / "migrations/007_ontology_revisions.sql"
            connection.exec_driver_sql(migration.read_text())
        if _image_columns_missing(connection):
            migration = Path(__file__).resolve().parents[3] / "migrations/008_image_runs.sql"
            connection.exec_driver_sql(migration.read_text())
        if _cursor_columns_missing(connection):
            migration = Path(__file__).resolve().parents[3] / "migrations/009_new_rows.sql"
            connection.exec_driver_sql(migration.read_text())
        if installation.tables:
            conflict = connection.scalar(
                select(OntologySync.destination)
                .where(OntologySync.catalog == installation.name, OntologySync.destination.in_(installation.tables))
                .limit(1)
            )
            if conflict:
                raise ValueError(f"A managed sync destination cannot be a static source: {conflict}")
        with Session(bind=connection) as session, session.begin():
            bootstrap(session, installation)
            installed(session, installation)
        if not _legacy_schema(connection):
            return

        connection.exec_driver_sql("LOCK TABLE ontology_bindings, ontology_drafts, ontology_runs IN ACCESS EXCLUSIVE MODE")
        migration = Path(__file__).resolve().parents[3] / "migrations/002_single_installation.sql"
        connection.exec_driver_sql(migration.read_text())
        records = connection.exec_driver_sql(
            "SELECT catalog, pipeline, sources FROM ontology_bindings UNION ALL SELECT catalog, pipeline, sources FROM ontology_drafts"
        )
        for catalog, pipeline, sources in records:
            if catalog != installation.name or pipeline not in installation.pipeline_definitions:
                raise ValueError("Legacy ledger does not match the installed catalog and pipeline definitions")
            for source in sources.values():
                for item in [source, *(source.get("lookups") or [])]:
                    if item.get("table") is not None and item["table"] not in installation.tables:
                        raise ValueError("Legacy ledger refers to sources outside this installation")
