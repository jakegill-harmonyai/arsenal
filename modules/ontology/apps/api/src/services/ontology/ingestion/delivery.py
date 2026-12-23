"""Shared upload storage and source cutoff validation for independent and grouped deliveries."""

import os
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.lib.installation import Installation
from src.models.ontology.model import OntologySync
from src.models.ontology.sources import SourceVersion, SyncCoverage


def store_file(installation: Installation, sync: OntologySync, digest: str, data: bytes | bytearray) -> None:
    directory = installation.uploads / sync.owner.hex
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, delete=False) as file:
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            os.replace(file.name, directory / digest)
        finally:
            Path(file.name).unlink(missing_ok=True)


def attach_coverage(session: Session, sync: OntologySync, run_id: int, version: int, complete_through: datetime) -> None:
    definition = session.scalar(
        select(SourceVersion)
        .where(SourceVersion.catalog == sync.catalog, SourceVersion.table == sync.destination)
        .order_by(SourceVersion.version.desc())
        .limit(1)
    )
    if not definition or definition.version != version or not sync.checkpoint or definition.table_uuid != sync.checkpoint["uuid"]:
        raise HTTPException(409, "Expected the current source definition for this sync")
    if complete_through > session.scalar(select(func.clock_timestamp())):
        raise HTTPException(422, "Coverage cannot extend into the future")
    session.add(SyncCoverage(sync_run_id=run_id, definition_id=definition.id, complete_through=complete_through))
