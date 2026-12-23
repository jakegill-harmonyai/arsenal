'''Worker ownership and recovery for interrupted runs.'''

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from ontology.engines import can_resubmit
from ontology.model import Binding, Run
from src.models.ontology.model import OntologyRun
from src.models.ontology.population import Selection
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus
from src.services.ontology.management.store import active_id

LEASE = timedelta(seconds=90)
MAX_ATTEMPTS = 3
RETRY_DELAY = timedelta(seconds=5)
REMOTE_UNCONFIRMED = "Remote execution outcome unknown. Verify the remote job before resubmitting."


@dataclass(frozen=True)
class RunAttempt:
    run_id: int
    claim_id: UUID
    number: int
    manifest: Run
    runtime_config: dict
    ontology_revision: int | None


class RunAttemptService:
    '''Each claim owns a unique output table. Only a current, unexpired claim can finish a run.'''

    def __init__(self, db_session: Session, catalog: str, *, now: datetime | None = None):
        self.db_session = db_session
        self.catalog = catalog
        self._now = now

    def _clock(self):
        return self._now if self._now is not None else func.clock_timestamp()

    # region Core - Run attempts

    def amend_run_running(self) -> RunAttempt | None:
        '''Give each retry a fresh claim and stop after repeated lease expiry.'''
        run = self._query_next_run()
        if run is None:
            return None
        remote_lost = run.status == OntologyRunStatus.RUNNING and not can_resubmit(run.runtime_config["engine"])
        if remote_lost or run.attempt >= MAX_ATTEMPTS:
            run.status = OntologyRunStatus.FAILED
            run.claim_id = run.lease_until = None
            run.finished_at = self._clock()
            run.retry_at = None
            run.error = REMOTE_UNCONFIRMED if remote_lost else "Attempt limit reached after worker lease expired"
            self.db_session.commit()
            return None

        claim_id = uuid4()
        run.attempt += 1
        run.retry_at = run.error = None
        run.claim_id = claim_id
        run.lease_until = self._clock() + LEASE
        run.status = OntologyRunStatus.RUNNING
        if run.started_at is None:
            run.started_at = self._clock()
        binding = run.binding
        manifest = Run(
            id=claim_id.hex,
            catalog=self.catalog,
            pipeline=binding.pipeline_definition,
            binding=Binding(pipeline=binding.pipeline, sources=binding.sources),
            inputs=run.inputs,
            runtime=run.runtime,
            engine=run.runtime_config["engine"],
            engine_version="pending",
        )
        attempt = RunAttempt(run.id, claim_id, run.attempt, manifest, run.runtime_config, run.ontology_revision)
        self.db_session.commit()
        return attempt

    def amend_run_lease_until(self, attempt: RunAttempt) -> bool:
        '''Only the current worker may extend a live lease.'''
        return self._amend_run(attempt, lease_until=self._clock() + LEASE)

    def end_run(self, attempt: RunAttempt, error: str | None = None, *, transient: bool = False) -> bool:
        '''A successful run requires a validated output snapshot.'''
        run = attempt.manifest
        if error is not None and transient:
            if not can_resubmit(run.engine):
                # A remote attempt may still be running after its worker loses the response.
                error = REMOTE_UNCONFIRMED
            elif attempt.number < MAX_ATTEMPTS:
                return self._amend_run(
                    attempt,
                    status=OntologyRunStatus.QUEUED,
                    retry_at=self._clock() + RETRY_DELAY * (2 ** (attempt.number - 1)),
                    error=error,
                    claim_id=None,
                    lease_until=None,
                )
        if error is None and run.output is None:
            raise ValueError("A successful run requires a validated output")
        return self._amend_run(
            attempt,
            status=OntologyRunStatus.SUCCEEDED if error is None else OntologyRunStatus.FAILED,
            output=run.output.model_dump() if error is None else None,
            engine_version=None if run.engine_version == "pending" else run.engine_version,
            error=error,
            finished_at=self._clock(),
            claim_id=None,
            lease_until=None,
        )

    def _amend_run(self, attempt: RunAttempt, **values) -> bool:
        '''Late workers cannot change a cancelled, expired or reassigned run.'''
        statement = (
            update(OntologyRun)
            .where(
                OntologyRun.catalog == self.catalog,
                OntologyRun.id == attempt.run_id,
                OntologyRun.claim_id == attempt.claim_id,
                OntologyRun.status == OntologyRunStatus.RUNNING,
                OntologyRun.lease_until > self._clock(),
            )
            .values(**values)
            .returning(OntologyRun.id)
        )
        success = values.get("status") == OntologyRunStatus.SUCCEEDED
        if success:
            active_id(self.db_session, self.catalog, shared=True)
        changed = self.db_session.scalar(statement)
        if success and changed is not None:
            run = self.db_session.get(OntologyRun, attempt.run_id)
            if run.kind == OntologyRunKind.REFRESH and run.ontology_revision is not None:
                self.db_session.execute(
                    update(Selection)
                    .where(
                        Selection.catalog == self.catalog,
                        Selection.pipeline == attempt.manifest.pipeline.identifier,
                        Selection.revision <= run.ontology_revision,
                        or_(Selection.binding_id == run.binding_id, Selection.binding_id.is_(None)),
                        or_(Selection.run_id < run.id, Selection.run_id.is_(None)),
                    )
                    .values(run_id=run.id)
                )
        self.db_session.commit()
        return changed is not None

    # endregion

    # region Helper - Queries

    def _query_next_run(self) -> OntologyRun | None:
        '''Workers can claim queued or expired work without waiting on other claims.'''
        return self.db_session.scalar(
            select(OntologyRun)
            .options(joinedload(OntologyRun.binding))
            .where(
                OntologyRun.catalog == self.catalog,
                or_(
                    (OntologyRun.status == OntologyRunStatus.QUEUED)
                    & or_(OntologyRun.retry_at.is_(None), OntologyRun.retry_at <= self._clock()),
                    (OntologyRun.status == OntologyRunStatus.RUNNING) & (OntologyRun.lease_until <= self._clock()),
                ),
            )
            .order_by(OntologyRun.id)
            .limit(1)
            .with_for_update(of=OntologyRun, skip_locked=True)
        )

    # endregion
