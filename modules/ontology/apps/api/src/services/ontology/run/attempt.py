'''Worker ownership and recovery for interrupted runs.'''

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from ontology import container
from ontology.engines import can_resubmit
from ontology.incremental import PriorResult, eligible
from ontology.model import Binding, Run, Snapshot
from src.models.ontology.batches import PartialRefresh, RunStep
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
    prior: PriorResult | None = None
    verify: Snapshot | None = None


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
            binding=Binding(pipeline=binding.pipeline, sources=binding.sources).pinned(run.inputs),
            inputs=run.inputs,
            parameters=run.parameters,
            runtime=run.runtime,
            engine=run.runtime_config["engine"],
            engine_version="pending",
        )
        prior = None
        verify = None
        if run.kind == OntologyRunKind.REFRESH and eligible(manifest):
            prior = self._prior(run)
        elif run.replay_of and (manifest.engine == "python" or self.db_session.get(PartialRefresh, run.replay_of)):
            # Core cannot see whether code in an image repeats itself, so a replay has to show it.
            original = self.db_session.get(OntologyRun, run.replay_of).output
            verify = Snapshot.model_validate(original) if original else None
        attempt = RunAttempt(run.id, claim_id, run.attempt, manifest, run.runtime_config, run.ontology_revision, prior, verify)
        self.db_session.commit()
        return attempt

    def _prior(self, run: OntologyRun) -> PriorResult | None:
        previous = self.db_session.scalar(
            select(OntologyRun)
            .where(
                OntologyRun.catalog == run.catalog,
                OntologyRun.binding_id == run.binding_id,
                OntologyRun.id < run.id,
                OntologyRun.kind == OntologyRunKind.REFRESH,
                OntologyRun.status == OntologyRunStatus.SUCCEEDED,
            )
            .order_by(OntologyRun.id.desc())
            .limit(1)
        )
        if not previous or previous.ontology_revision != run.ontology_revision or previous.runtime_config != run.runtime_config:
            return None
        if previous.inputs.keys() != run.inputs.keys() or previous.inputs == run.inputs:
            return None
        return PriorResult(
            previous.id,
            {name: Snapshot.model_validate(ref) for name, ref in previous.inputs.items()},
            Snapshot.model_validate(previous.output),
            previous.engine_version,
        )

    def amend_run_lease_until(self, attempt: RunAttempt) -> bool:
        '''Only the current worker may extend a live lease.'''
        return self._amend_run(attempt, lease_until=self._clock() + LEASE)

    def end_run(self, attempt: RunAttempt, error: str | None = None, *, transient: bool = False, affected: int | None = None) -> bool:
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
            affected=affected,
            engine_version=None if run.engine_version == "pending" else run.engine_version,
            error=error,
            finished_at=self._clock(),
            claim_id=None,
            lease_until=None,
        )

    def _amend_run(self, attempt: RunAttempt, *, affected: int | None = None, **values) -> bool:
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
            if affected is not None and attempt.prior:
                self.db_session.add(PartialRefresh(run_id=attempt.run_id, base_run_id=attempt.prior.run_id, affected_keys=affected))
            samples = {node: sample.model_dump() for node, sample in attempt.manifest.samples.items()}
            self.db_session.add_all(
                RunStep(run_id=attempt.run_id, node=node, rows=rows, sample=samples.get(node)) for node, rows in attempt.manifest.rows.items()
            )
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
        # A run in an image waits for a worker that can start containers. Any worker can claim the rest.
        engine = OntologyRun.runtime_config["engine"].astext
        return self.db_session.scalar(
            select(OntologyRun)
            .options(joinedload(OntologyRun.binding))
            .where(
                OntologyRun.catalog == self.catalog,
                True if container.available() else engine != "python",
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
