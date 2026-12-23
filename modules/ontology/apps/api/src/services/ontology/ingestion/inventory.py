"""Resolve only the last completed extraction for each installed sync."""

from datetime import datetime

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, aliased

from ontology.connectors import Connection
from ontology.model import Snapshot
from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.models.ontology.extraction import ExtractionGroup, GroupMember
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.registry import OntologyRunStatus


def definition(config: Connection, resource: str) -> dict:
    """Bind one resource so approving another one never invalidates an unrelated sync."""
    selected = config.model_dump(mode="json")
    selected["resources"] = {resource: selected["resources"][resource]}
    selected["version"] = 1
    return selected


def installed(installation: Installation, sync: OntologySync) -> bool:
    config = installation.connections.get(sync.connection)
    return bool(
        config
        and sync.destination not in installation.tables
        and sync.resource in config.resources
        and definition(config, sync.resource) == sync.definition
    )


def registered_sources(installation: Installation) -> set[str]:
    """Existing pins only need an approved resource, even while a group awaits its first export."""
    names = set(installation.tables)
    if installation.connections:
        with Session(get_engine()) as session:
            rows = session.scalars(select(OntologySync).where(OntologySync.catalog == installation.name, OntologySync.checkpoint.is_not(None)))
            names.update(sync.destination for sync in rows if installed(installation, sync))
    return names


def managed_inputs(installation: Installation) -> dict[str, Snapshot]:
    """Registration and pinning use the same ledger read. The Iceberg head may be ahead of this commit."""
    if not installation.connections:
        return {}
    with Session(get_engine()) as session:
        query = (
            select(OntologySync)
            .outerjoin(GroupMember, GroupMember.sync_id == OntologySync.id)
            .outerjoin(ExtractionGroup, ExtractionGroup.id == GroupMember.group_id)
            .where(OntologySync.catalog == installation.name, OntologySync.checkpoint.is_not(None), ExtractionGroup.ready.is_not(False))
        )
        return {
            sync.destination: Snapshot.model_validate(sync.checkpoint)
            for sync in session.scalars(query.order_by(OntologySync.id))
            if installed(installation, sync)
        }


def sync_inventory(
    catalog: str, destinations: set[str] | None = None, *, completed_only: bool = False
) -> Select[tuple[OntologySync, OntologySyncRun | None, datetime | None, ExtractionGroup | None]]:
    """A pending upload must not clear a failure before it has committed a new checkpoint."""
    latest_attempt = func.max(OntologySyncRun.id)
    if completed_only:
        latest_attempt = latest_attempt.filter(OntologySyncRun.status.in_([OntologyRunStatus.SUCCEEDED, OntologyRunStatus.FAILED]))
    success = aliased(OntologySyncRun)
    syncs = select(OntologySync.id).where(OntologySync.catalog == catalog)
    if destinations is not None:
        syncs = syncs.where(OntologySync.destination.in_(destinations))
    latest = (
        select(
            OntologySyncRun.sync_id,
            latest_attempt.label("run_id"),
            func.max(OntologySyncRun.id).filter(OntologySyncRun.status == OntologyRunStatus.SUCCEEDED).label("success_id"),
        )
        .where(OntologySyncRun.catalog == catalog, OntologySyncRun.sync_id.in_(syncs))
        .group_by(OntologySyncRun.sync_id)
        .subquery()
    )
    return (
        select(OntologySync, OntologySyncRun, success.finished_at, ExtractionGroup)
        .outerjoin(GroupMember, GroupMember.sync_id == OntologySync.id)
        .outerjoin(ExtractionGroup, ExtractionGroup.id == GroupMember.group_id)
        .outerjoin(latest, latest.c.sync_id == OntologySync.id)
        .outerjoin(OntologySyncRun, OntologySyncRun.id == latest.c.run_id)
        .outerjoin(success, success.id == latest.c.success_id)
        .where(OntologySync.id.in_(syncs))
        .order_by(OntologySync.id)
    )
