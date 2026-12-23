"""Create immutable groups and reserve all member runs in one ledger transaction."""

import hashlib
from datetime import timedelta
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.lib.db.session import DbSession
from src.lib.installation import Installation, InstallationDep
from src.models.ontology.extraction import Extraction, ExtractionGroup, ExtractionPart, GroupMember
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.registry import OntologyRunStatus as Status
from src.models.ontology.sources import SourceVersion, SyncCoverage
from src.schemas.ontology.extraction import ExtractionRead, ExtractionWrite, GroupRead, GroupWrite, MemberCoverage, StagedFile
from src.schemas.ontology.ingestion import SyncRunRead

from .batches import has_feed
from .delivery import attach_coverage, store_file
from .inventory import installed


def _members(session: Session, group_id: int) -> list[OntologySync]:
    return list(session.scalars(select(OntologySync).join(GroupMember).where(GroupMember.group_id == group_id).order_by(OntologySync.id)))


def _active(session: Session, syncs: list[OntologySync]) -> bool:
    return (
        session.scalar(
            select(OntologySyncRun.id)
            .where(OntologySyncRun.sync_id.in_([s.id for s in syncs]), OntologySyncRun.status.in_([Status.QUEUED, Status.RUNNING]))
            .limit(1)
        )
        is not None
    )


def _describe(group: ExtractionGroup, syncs: list[OntologySync]) -> GroupRead:
    return GroupRead(
        name=group.name, syncs=[s.name for s in syncs], ready=group.ready, next_due=group.next_due, interval_seconds=group.interval_seconds
    )


def _reserve(session: Session, group: ExtractionGroup, syncs: list[OntologySync], body: ExtractionWrite, sizes: dict[str, int]) -> int:
    """The group row is locked. The active-run index also guards each destination."""
    leader = None
    for sync in syncs:
        run_id = session.scalar(
            insert(OntologySyncRun)
            .values(
                catalog=group.catalog,
                sync_id=sync.id,
                status=Status.QUEUED,
                request_id=body.request_id if leader is None else uuid4(),
                digest=body.files.get(sync.name),
                file_size=sizes.get(sync.name),
            )
            .on_conflict_do_nothing()
            .returning(OntologySyncRun.id)
        )
        if run_id is None:
            raise HTTPException(409, "Request ID in use or a member is already active")
        if leader is None:
            leader = run_id
            session.execute(insert(Extraction).values(id=leader, group_id=group.id))
        session.add(ExtractionPart(extraction_id=leader, run_id=run_id))
        if cutoff := body.coverage.get(sync.name):
            attach_coverage(session, sync, run_id, cutoff.source_version, cutoff.complete_through)
    return leader


def schedule_groups(session: Session, installation: Installation) -> None:
    due = session.scalars(
        select(ExtractionGroup)
        .where(ExtractionGroup.catalog == installation.name, ExtractionGroup.next_due <= func.now())
        .order_by(ExtractionGroup.next_due)
        .limit(20)
        .with_for_update(skip_locked=True)
    )
    for group in due:
        group.next_due = func.now() + timedelta(seconds=group.interval_seconds)
        syncs = _members(session, group.id)
        if not _active(session, syncs) and all(installed(installation, sync) for sync in syncs):
            _reserve(session, group, syncs, ExtractionWrite(request_id=uuid4()), {})


class ExtractionService:
    def __init__(self, session: Session, installation: Installation):
        self.session = session
        self.installation = installation
        self.catalog = installation.name

    def _group(self, name: str, *, lock: bool = False) -> ExtractionGroup:
        query = select(ExtractionGroup).where(ExtractionGroup.catalog == self.catalog, ExtractionGroup.name == name)
        group = self.session.scalar(query.with_for_update() if lock else query)
        if group is None:
            raise HTTPException(404, "Unknown extraction group")
        return group

    def create(self, body: GroupWrite) -> GroupRead:
        syncs = list(
            self.session.scalars(
                select(OntologySync)
                .where(OntologySync.catalog == self.catalog, OntologySync.name.in_(body.syncs))
                .order_by(OntologySync.id)
                .with_for_update()
            )
        )
        if len(syncs) != len(body.syncs):
            raise HTTPException(404, "Unknown sync")
        if any(not installed(self.installation, sync) for sync in syncs):
            raise HTTPException(409, "A group resource changed")
        if any(sync.interval_seconds for sync in syncs) or _active(self.session, syncs):
            raise HTTPException(409, "Group members must be idle syncs without independent schedules")
        grouped = self.session.scalar(select(GroupMember.sync_id).where(GroupMember.sync_id.in_([s.id for s in syncs])))
        if has_feed(self.session, [s.id for s in syncs]):
            raise HTTPException(409, "A batch feed cannot join a full extraction group")
        if grouped:
            raise HTTPException(409, "A sync already belongs to another group")
        files = all(s.definition["connector"] == "files" for s in syncs)
        if files and body.interval_seconds:
            raise HTTPException(422, "File groups require an export manifest")
        if not files and len({s.connection for s in syncs}) != 1:
            raise HTTPException(422, "Group one SQL connection or a set of file resources")
        group = self.session.scalar(
            insert(ExtractionGroup)
            .values(
                catalog=self.catalog, name=body.name, interval_seconds=body.interval_seconds, next_due=func.now() if body.interval_seconds else None
            )
            .on_conflict_do_nothing()
            .returning(ExtractionGroup)
        )
        if group is None:
            raise HTTPException(409, "Group name already registered")
        self.session.add_all(GroupMember(group_id=group.id, sync_id=s.id) for s in syncs)
        result = _describe(group, syncs)
        self.session.commit()
        return result

    def groups(self) -> list[GroupRead]:
        rows = self.session.execute(
            select(ExtractionGroup, OntologySync)
            .join(GroupMember, GroupMember.group_id == ExtractionGroup.id)
            .join(OntologySync, GroupMember.sync_id == OntologySync.id)
            .where(ExtractionGroup.catalog == self.catalog)
            .order_by(ExtractionGroup.name, OntologySync.id)
        )
        grouped = {}
        for group, sync in rows:
            grouped.setdefault(group, []).append(sync)
        return [_describe(group, members) for group, members in grouped.items()]

    def stage(self, group: str, name: str, data: bytearray) -> StagedFile:
        sync = next((s for s in _members(self.session, self._group(group).id) if s.name == name), None)
        if sync is None:
            raise HTTPException(404, "Unknown group member")
        if sync.definition["connector"] != "files" or not installed(self.installation, sync):
            raise HTTPException(409, "Expected an installed file sync")
        digest = hashlib.sha256(data).hexdigest()
        store_file(self.installation, sync, digest, data)
        return StagedFile(sync=name, sha256=digest, size=len(data))

    def submit(self, name: str, body: ExtractionWrite) -> ExtractionRead:
        group = self._group(name, lock=True)
        existing = self.session.scalar(
            select(OntologySyncRun.id).where(OntologySyncRun.catalog == self.catalog, OntologySyncRun.request_id == body.request_id)
        )
        if existing:
            extraction = self.session.get(Extraction, existing)
            if not extraction or extraction.group_id != group.id:
                raise HTTPException(409, "Request ID already used for a different extraction")
            prior = self.get(existing)
            files = {part.sync: part.file_sha256 for part in prior.members if part.file_sha256}
            if files != body.files or prior.coverage != body.coverage:
                raise HTTPException(409, "Request ID already used for a different manifest")
            return prior
        syncs = _members(self.session, group.id)
        if _active(self.session, syncs):
            raise HTTPException(409, "A group extraction is already active")
        names = {s.name for s in syncs}
        files = {s.name for s in syncs if s.definition["connector"] == "files"}
        if set(body.files) != files or body.coverage.keys() - names:
            raise HTTPException(422, "Supply exactly one digest per file member and coverage only for members")
        sizes = {}
        for sync in syncs:
            if not installed(self.installation, sync):
                raise HTTPException(409, "A group resource changed")
            if sync.name in files:
                path = self.installation.uploads / sync.owner.hex / body.files[sync.name]
                if not path.is_file():
                    raise HTTPException(409, f"Missing staged file for {sync.name}")
                sizes[sync.name] = path.stat().st_size
        run_id = _reserve(self.session, group, syncs, body, sizes)
        result = self.get(run_id)
        self.session.commit()
        return result

    def _read(self, ids: list[int]) -> list[ExtractionRead]:
        if not ids:
            return []
        rows = self.session.execute(
            select(
                ExtractionPart.extraction_id,
                ExtractionGroup.name,
                OntologySync.name,
                OntologySyncRun,
                SourceVersion.version,
                SyncCoverage.complete_through,
            )
            .select_from(ExtractionPart)
            .join(Extraction, Extraction.id == ExtractionPart.extraction_id)
            .join(ExtractionGroup, ExtractionGroup.id == Extraction.group_id)
            .join(OntologySyncRun, OntologySyncRun.id == ExtractionPart.run_id)
            .join(OntologySync, OntologySync.id == OntologySyncRun.sync_id)
            .outerjoin(SyncCoverage, SyncCoverage.sync_run_id == OntologySyncRun.id)
            .outerjoin(SourceVersion, SourceVersion.id == SyncCoverage.definition_id)
            .where(ExtractionGroup.catalog == self.catalog, ExtractionPart.extraction_id.in_(ids))
            .order_by(ExtractionPart.extraction_id.desc(), OntologySyncRun.id)
        )
        results = {}
        for key, group, sync, run, version, cutoff in rows:
            if key not in results:
                results[key] = ExtractionRead(id=key, group=group, request_id=run.request_id, status=run.status, members=[], coverage={})
            results[key].members.append(SyncRunRead.from_run(run, sync))
            if cutoff is not None:
                results[key].coverage[sync] = MemberCoverage(source_version=version, complete_through=cutoff)
        return list(results.values())

    def get(self, extraction_id: int) -> ExtractionRead:
        result = self._read([extraction_id])
        if not result:
            raise HTTPException(404, "Unknown extraction")
        return result[0]

    def history(self, name: str, before: int | None, limit: int) -> list[ExtractionRead]:
        query = select(Extraction.id).where(Extraction.group_id == self._group(name).id)
        if before is not None:
            query = query.where(Extraction.id < before)
        return self._read(list(self.session.scalars(query.order_by(Extraction.id.desc()).limit(limit))))


def get_extraction_service(session: DbSession, installation: InstallationDep) -> ExtractionService:
    return ExtractionService(session, installation)


ExtractionServiceDep = Annotated[ExtractionService, Depends(get_extraction_service), Inject(get_extraction_service)]
