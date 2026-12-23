"""Manage proposed changes, immutable model history and transactional activation for one spoke."""

from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request
from fastmcp.dependencies import Depends as Inject
from fastmcp.server.dependencies import get_http_request
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from src.lib.db.pagination import Page, get_before_id, to_page
from src.lib.db.session import DbSession
from src.lib.installation import Installation
from src.models.ontology.management import ActiveRevision, ChangeSet, Revision
from src.schemas.ontology.management import (
    Activation,
    CandidateWrite,
    Definition,
    Evidence,
    ModelRead,
    ObjectComparison,
    ObjectComparisonRequest,
    Proposal,
    ProposalRead,
    ReplaceProposal,
    Review,
    RevisionRead,
)
from src.services.ontology.management.candidates import Candidates, promote
from src.services.ontology.management.changeover import ContractPlan
from src.services.ontology.management.comparison import ObjectPair
from src.services.ontology.management.resolve import digest, fingerprints, resolve
from src.services.ontology.management.review import apply_edits, check_identities, differences, impact
from src.services.ontology.management.schedules import SchedulePlan
from src.services.ontology.management.store import active_id, load_definition, write_revision
from src.services.ontology.pipeline.catalog import with_pipelines


class ManagementService:
    def __init__(self, session: Session, inventory: Installation):
        self.session = session
        self.inventory = inventory
        self.catalog = inventory.name

    def _revision(self, revision: int) -> Revision:
        row = self.session.scalar(select(Revision).where(Revision.catalog == self.catalog, Revision.id == revision))
        if row is None:
            raise HTTPException(404, "Unknown ontology revision")
        return row

    def model(self, revision: int | None = None) -> ModelRead:
        current = self._revision(revision if revision is not None else active_id(self.session, self.catalog))
        definition, _ = load_definition(self.session, current.id)
        return ModelRead(revision=RevisionRead.model_validate(current, from_attributes=True), definition=definition)

    def revisions(self, limit: int, cursor: str | None) -> Page[RevisionRead]:
        key = f"revisions:{self.catalog}"
        query = select(Revision).where(Revision.catalog == self.catalog).order_by(Revision.id.desc())
        if before := get_before_id(cursor, key):
            query = query.where(Revision.id < before)
        rows = self.session.scalars(query.limit(limit + 1))
        return to_page([RevisionRead.model_validate(r, from_attributes=True) for r in rows], limit, key)

    def changes(self, state: Literal["draft", "activated", "discarded"] | None, limit: int, cursor: str | None) -> Page[ProposalRead]:
        key = f"changes:{self.catalog}:{state}"
        query = select(ChangeSet).where(ChangeSet.catalog == self.catalog).order_by(ChangeSet.id.desc())
        if state:
            query = query.where(ChangeSet.state == state)
        if before := get_before_id(cursor, key):
            query = query.where(ChangeSet.id < before)
        rows = self.session.scalars(query.limit(limit + 1))
        return to_page([ProposalRead.model_validate(r, from_attributes=True) for r in rows], limit, key)

    def _change(self, change_id: int, *, lock: bool = False) -> ChangeSet:
        query = select(ChangeSet).where(ChangeSet.catalog == self.catalog, ChangeSet.id == change_id)
        row = self.session.scalar(query.with_for_update() if lock else query)
        if row is None:
            raise HTTPException(404, "Unknown change set")
        return row

    def change(self, change_id: int) -> ProposalRead:
        return ProposalRead.model_validate(self._change(change_id), from_attributes=True)

    def _check_base(self, base: int, *, lock: bool = False) -> None:
        active = active_id(self.session, self.catalog, lock=lock)
        if active != base:
            raise HTTPException(409, {"message": "Ontology changed. Review against the active revision.", "active_revision": active})

    def _save(self, change: ChangeSet) -> ProposalRead:
        self.session.add(change)
        self.session.flush()
        result = ProposalRead.model_validate(change, from_attributes=True)
        self.session.commit()
        return result

    def _proposal(self, body: Proposal) -> dict:
        self._check_base(body.base_revision)
        if body.restore_revision is not None:
            self._revision(body.restore_revision)
        return body.model_dump(mode="json", exclude={"version"})

    def propose(self, body: Proposal) -> ProposalRead:
        return self._save(ChangeSet(catalog=self.catalog, version=1, state="draft", proposal=self._proposal(body)))

    @staticmethod
    def _check_draft(change: ChangeSet, version: int) -> None:
        if change.version != version or change.state != "draft":
            raise HTTPException(409, "Change set was edited or closed. Reload before continuing.")

    def replace(self, change_id: int, body: ReplaceProposal) -> ProposalRead:
        row = self._change(change_id, lock=True)
        self._check_draft(row, body.version)
        row.proposal = self._proposal(body)
        row.version += 1
        return self._save(row)

    def discard(self, change_id: int, version: int) -> ProposalRead:
        row = self._change(change_id, lock=True)
        self._check_draft(row, version)
        row.state = "discarded"
        return self._save(row)

    def _review(
        self, change: ChangeSet, *, lock: bool, selection: Evidence | None = None, prepare: bool = False
    ) -> tuple[Review, Definition, Definition, Candidates | None, ContractPlan, SchedulePlan]:
        proposal = Proposal.model_validate(change.proposal)
        self._check_base(proposal.base_revision, lock=lock)
        inventory = with_pipelines(self.session, self.inventory)
        base, prior = load_definition(self.session, proposal.base_revision)
        if proposal.restore_revision is not None:
            candidate, prior = load_definition(self.session, proposal.restore_revision)
        else:
            candidate = apply_edits(base, proposal.edits)
        changes = differences(base, candidate)
        issues = check_identities(self.session, self.catalog, base, candidate, proposal.restore_revision is not None)
        pipelines, affected, applications = impact(self.session, inventory, base, candidate, changes)
        review = Review(
            change_id=change.id,
            version=change.version,
            base_revision=proposal.base_revision,
            changes=changes,
            affected_pipelines=pipelines,
            affected_applications=[str(row.application_id) for row in applications],
            issues=issues,
            review_token=None,
        )
        candidates = None
        contracts = ContractPlan()
        schedules = SchedulePlan()
        try:
            view = resolve(inventory, candidate, proposal.base_revision)
            hashes = fingerprints(inventory, candidate)
            for pipeline in sorted(hashes.keys() & inventory.retired):
                review.issues.append(f"{pipeline} is retired. Select an active version.")
            for pipeline in sorted(hashes.keys() & prior.keys()):
                if hashes[pipeline] != prior[pipeline]:
                    review.issues.append(f"{pipeline} changed in place. Install the expected version.")
            candidates = Candidates(self.session, change, base, candidate, view, lock=lock and not prepare)
            if not review.issues and not prepare:
                reviewed, pins = candidates.review(selection)
                review.run_ids = reviewed.run_ids
                review.retained_runs = candidates.retained
                before = resolve(inventory, base, proposal.base_revision)
                contracts.review(review, candidates, before, base, candidate, affected, applications)
                schedules.review(review, candidates, base, candidate)
                if not review.issues:
                    review.review_token = digest(
                        [
                            self.catalog,
                            change.proposal,
                            candidate.model_dump(),
                            hashes,
                            pins,
                            contracts.revisions,
                            contracts.evidence(),
                            schedules.revisions,
                            review.model_dump(mode="json"),
                        ]
                    )
        except HTTPException as error:
            review.issues.append(str(error.detail))
        except ValueError as error:
            review.issues.append(str(error))
        return review, candidate, base, candidates, contracts, schedules

    def queue(self, change_id: int, body: CandidateWrite) -> dict[str, int]:
        change = self._change(change_id, lock=True)
        self._check_draft(change, body.version)
        review, _, _, candidates, _, _ = self._review(change, lock=True, prepare=True)
        if review.issues or candidates is None:
            raise HTTPException(409, review.issues)
        try:
            return candidates.queue(body)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    def compare(self, change_id: int, body: ObjectComparisonRequest) -> ObjectComparison:
        """Keep both selections consistent, including when a competing activation commits during the request."""
        self.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        change = self._change(change_id)
        self._check_draft(change, body.version)
        review, proposal, base, candidates, _, _ = self._review(change, lock=False, prepare=True)
        if review.issues or candidates is None:
            raise HTTPException(409, review.issues)
        try:
            reviewed, _ = candidates.review(body)
            pair = ObjectPair.capture(candidates, base, proposal, body)
            self.session.rollback()
            return pair.compare(self.inventory, review, body, reviewed)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    def validate(self, change_id: int, selection: Evidence | None = None) -> Review:
        change = self._change(change_id)
        self._check_draft(change, change.version)
        review, _, _, _, contracts, _ = self._review(change, lock=False, selection=selection)
        self.session.rollback()
        contracts.verify(self.inventory, review)
        return review

    def activate(self, change_id: int, body: Activation) -> RevisionRead:
        """Serialize writers, re-evaluate impact and commit all rows with their pointer and receipt."""
        # A key scan can take seconds. Release the locks, then repeat the metadata
        # check against the same token (which includes both immutable key columns).
        verified = False
        while True:
            change = self._change(change_id, lock=True)
            if change.state == "activated" and change.version == body.version and change.accepted_token == body.review_token:
                return RevisionRead.model_validate(self._revision(change.result_revision), from_attributes=True)
            self._check_draft(change, body.version)
            review, model, base, candidates, contracts, schedules = self._review(change, lock=True, selection=body)
            if candidates is None or body.review_token != review.review_token:
                raise HTTPException(409, review.issues or ["Review the current proposal before activating it."])
            if verified or not contracts.comparisons:
                break
            self.session.rollback()
            contracts.verify(self.inventory, review)
            if review.issues:
                raise HTTPException(409, review.issues)
            verified = True
        if review.changes:
            revision = write_revision(
                self.session, candidates.view, model, review.base_revision, change.proposal["author"], change.proposal["summary"]
            )
            candidates.remember(review.base_revision)
            promote(self.session, self.catalog, revision.id, base, model, review.run_ids)
            contracts.apply()
            schedules.apply(candidates)
            self.session.execute(update(ActiveRevision).where(ActiveRevision.catalog == self.catalog).values(revision=revision.id))
        else:
            revision = self._revision(review.base_revision)
        change.state = "activated"
        change.result_revision = revision.id
        change.accepted_token = body.review_token
        result = RevisionRead.model_validate(revision, from_attributes=True)
        self.session.commit()
        return result


def get_management_service(session: DbSession, request: Annotated[Request, Inject(get_http_request)]) -> ManagementService:
    return ManagementService(session, request.app.state.installation)


ManagementServiceDep = Annotated[ManagementService, Depends(get_management_service), Inject(get_management_service)]
