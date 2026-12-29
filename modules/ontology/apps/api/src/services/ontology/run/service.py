'''Durable submission, replay and cancellation of ontology runs.'''

import json
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from ontology.iceberg import tables
from ontology.model import PUBLISHED, PipelineDefinition, PythonPlan, Run, Snapshot
from src.lib.db.pagination import Page, get_before_id, to_page
from src.lib.db.session import DbSession, release_db_connection
from src.models.ontology.batches import RunStep
from src.models.ontology.model import OntologyBinding, OntologyRun
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus
from src.schemas.ontology.run import ReplayWrite, RowsRead, RunDetailRead, RunRead, RunWrite
from src.services.ontology.binding.service import BindingService, BindingServiceDep
from src.services.ontology.catalog.service import CatalogService, CatalogServiceDep
from src.services.ontology.management.store import active_id
from src.services.ontology.pipeline.catalog import require_active
from src.services.ontology.publication.pins import current_pins, published_inputs
from src.services.ontology.refresh.policy import RefreshPolicyService, RefreshPolicyServiceDep
from src.services.ontology.run.preview import query_step
from src.services.ontology.run.queue import enqueue, run_parameters, same_parameters
from src.services.ontology.run.sources import run_detail


class RunService:
    '''A refresh selects source snapshots once. A replay keeps the original inputs and binding revision.'''

    def __init__(self, db_session: Session, bindings: BindingService, catalog: CatalogService, policies: RefreshPolicyService):
        self.db_session = db_session
        self.bindings = bindings
        self.catalog = catalog
        self.policies = policies
        self.name = catalog.installation.name

    # region Core - Runs

    def _detail(self, run: OntologyRun) -> RunDetailRead:
        return run_detail(self.db_session, run)

    def get_run(self, run_id: int) -> RunDetailRead:
        return self._detail(self._query_run(run_id))

    def get_runs(self, pipeline: str | None, status: OntologyRunStatus | None, limit: int, cursor: str | None) -> Page[RunRead]:
        '''Run history cursors apply only to the original filters.'''
        fingerprint = json.dumps(["runs", self.name, pipeline, status])
        rows = self._query_runs(pipeline, status, get_before_id(cursor, fingerprint), limit + 1)
        return to_page([RunRead.model_validate(row) for row in rows], limit, fingerprint)

    def get_step_rows(self, run_id: int, step: str, limit: int) -> RowsRead:
        '''Show how a successful run produced its output without rereading newer source data.'''
        row = self._query_run(run_id)
        if row.status != OntologyRunStatus.SUCCEEDED:
            raise HTTPException(409, "Only a successful run can be previewed")
        binding, definition, _ = self.bindings.get_binding_definition(row.binding_id)
        if isinstance(definition.query, PythonPlan):
            return self._get_saved_rows(run_id, step, limit)
        run = Run(
            id=str(row.id),
            pipeline=definition,
            binding=binding,
            runtime=row.runtime,
            engine=row.runtime_config["engine"],
            engine_version=row.engine_version or "unknown",
            catalog=self.name,
            inputs=row.inputs,
        )
        release_db_connection(self.db_session)
        return query_step(self.catalog.installation.catalog, run_id, run, step, limit)

    def _get_saved_rows(self, run_id: int, step: str, limit: int) -> RowsRead:
        '''Only the image could compute these again, so its run kept the first rows of every step.'''
        saved = self.db_session.get(RunStep, (run_id, step))
        if saved is None or saved.sample is None:
            raise HTTPException(404, "No saved rows for this step")
        return RowsRead(run_id=run_id, rows=saved.sample["rows"][:limit], truncated=saved.rows > min(limit, len(saved.sample["rows"])))

    def append_run(self, body: RunWrite) -> RunDetailRead:
        return self._append_run_queued(
            body.binding_id, body.request_id, OntologyRunKind(body.kind), parameters=body.parameters, restart=body.restart
        )

    def append_replay(self, run_id: int, body: ReplayWrite) -> RunDetailRead:
        '''Only a finished run can serve as a replay source.'''
        original = self._query_run(run_id)
        if original.status in (OntologyRunStatus.QUEUED, OntologyRunStatus.RUNNING):
            raise HTTPException(409, "The original run is still active")
        return self._append_run_queued(original.binding_id, body.request_id, OntologyRunKind.REPLAY, original, body.runtime or original.runtime)

    def amend_run_cancelled(self, run_id: int) -> RunDetailRead:
        '''Revoking the claim prevents an active worker from publishing a late result.'''
        run = self._query_run(run_id, lock=True)
        if run.status == OntologyRunStatus.CANCELLED:
            return self._detail(run)
        if run.status not in (OntologyRunStatus.QUEUED, OntologyRunStatus.RUNNING):
            raise HTTPException(409, "Run already finished")
        run.status = OntologyRunStatus.CANCELLED
        run.retry_at = None
        run.claim_id = run.lease_until = None
        run.finished_at = func.clock_timestamp()
        self.db_session.flush()
        result = self._detail(run)
        self.db_session.commit()
        return result

    def _append_run_queued(
        self,
        binding_id: int,
        request_id: UUID,
        kind: OntologyRunKind,
        original: OntologyRun | None = None,
        runtime: str | None = None,
        *,
        parameters: dict[str, str] | None = None,
        restart: bool = False,
    ) -> RunDetailRead:
        '''Retrying a submission returns the original run with its original inputs.'''
        replay_of = original.id if original else None
        given = parameters or {}
        existing = self._query_run_by_request_id(request_id)
        if existing:
            self._refuse_conflicting_request(existing, binding_id, kind, replay_of, runtime, given)
            return self._detail(existing)

        binding, definition, default_runtime = self.bindings.get_binding_definition(binding_id)
        if not original and binding.pipeline in self.catalog.installation.retired:
            raise HTTPException(409, "Pipeline is retired")
        runtime = runtime or default_runtime
        config = self.catalog.get_runtime(runtime, definition)
        if original:
            self.catalog.refuse_uninstalled_binding(binding, definition, replay=True)
            inputs = {name: Snapshot.model_validate(value) for name, value in original.inputs.items()}
            if runtime == original.runtime and original.runtime_config != config.model_dump():
                raise HTTPException(409, "Original runtime configuration changed")
            values = original.parameters
        else:
            try:
                values = run_parameters(self.db_session, definition, given)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            if restart and not any(source.table == binding.previous for source in binding.sources.values()):
                raise HTTPException(422, f"{binding.pipeline} does not read its previous result")
            release_db_connection(self.db_session)
            inputs = self.catalog.get_inputs(binding, definition, restart=restart)
            installation = self.catalog.installation
            if kind == OntologyRunKind.REFRESH:
                self.policies.lock_selection(binding.pipeline, binding_id)
                # Another submission can finish while this request projects the Iceberg inputs.
                existing = self._query_run_by_request_id(request_id)
                if existing:
                    self._refuse_conflicting_request(existing, binding_id, kind, replay_of, runtime, given)
                    return self._detail(existing)
            if active_id(self.db_session, self.name, shared=True) != installation.model_revision:
                raise HTTPException(409, "Ontology changed during submission. Retry with the active model.")
            if binding.pipeline in installation.managed:
                require_active(self.db_session, self.name, definition)
            endpoints = installation.link_endpoints(binding.pipeline)
            if endpoints:
                pins = current_pins(self.db_session, installation, set(endpoints.values()))
                for field, key in installation.link_input_keys(binding.pipeline).items():
                    inputs[key] = pins[endpoints[field]].snapshot
            if kind == OntologyRunKind.REFRESH:
                if installation.selected_bindings.get(binding.pipeline, binding_id) != binding_id:
                    raise HTTPException(409, "Review the replacement binding through an ontology change")
                # Two runs cannot both continue the same previous result.
                if binding.previous in tables(binding) and (active := self._query_active_refresh(binding.pipeline)):
                    raise HTTPException(409, f"Refresh {active} is already active")
                self.policies.prepare_manual_refresh(binding.pipeline, binding_id, inputs, restart=restart)
            if any(name.startswith(PUBLISHED) for name in tables(binding)):
                pinned = {name: ref for name, ref in inputs.items() if name.startswith(PUBLISHED)}
                if pinned != published_inputs(self.db_session, installation, binding, restart=restart):
                    raise HTTPException(409, "Required inputs changed during submission. Retry the run.")

        enqueue(
            self.db_session,
            catalog=self.name,
            ontology_revision=original.ontology_revision if original else self.catalog.installation.model_revision,
            binding_id=binding_id,
            request_id=request_id,
            kind=kind,
            replay_of=replay_of,
            runtime=runtime,
            runtime_config=config.model_dump(),
            inputs=inputs,
            parameters=values,
        )
        run = self._query_run_by_request_id(request_id)
        self._refuse_conflicting_request(run, binding_id, kind, replay_of, runtime, given)
        result = self._detail(run)
        self.db_session.commit()
        return result

    @staticmethod
    def _refuse_conflicting_request(
        run: OntologyRun, binding_id: int, kind: OntologyRunKind, replay_of: int | None, runtime: str | None, given: dict[str, str]
    ) -> None:
        '''A request ID cannot be reused for a different operation.'''
        definition = PipelineDefinition.model_validate(run.binding.pipeline_definition)
        if (
            (run.binding_id, run.kind, run.replay_of) != (binding_id, kind, replay_of)
            or (runtime and run.runtime != runtime)
            or (replay_of is None and not same_parameters(definition, run.parameters, given))
        ):
            raise HTTPException(409, "Request ID already used for a different run")

    # endregion

    # region Helper - Queries

    def _query_run(self, run_id: int, lock: bool = False) -> OntologyRun:
        '''Cancellation must take exclusive ownership before changing run status.'''
        query = select(OntologyRun).options(joinedload(OntologyRun.binding)).where(OntologyRun.catalog == self.name, OntologyRun.id == run_id)
        if lock:
            query = query.with_for_update(of=OntologyRun)
        run = self.db_session.scalar(query)
        if run is None:
            raise HTTPException(404, "Unknown run")
        return run

    def _query_run_by_request_id(self, request_id: UUID) -> OntologyRun | None:
        '''Request IDs are unique within one catalog.'''
        return self.db_session.scalar(
            select(OntologyRun).options(joinedload(OntologyRun.binding)).where(OntologyRun.catalog == self.name, OntologyRun.request_id == request_id)
        )

    def _query_active_refresh(self, pipeline: str) -> int | None:
        '''Another version of the same pipeline continues the same history.'''
        return self.db_session.scalar(
            select(OntologyRun.id)
            .join(OntologyRun.binding)
            .where(
                OntologyRun.catalog == self.name,
                OntologyRun.kind == OntologyRunKind.REFRESH,
                OntologyRun.status.in_([OntologyRunStatus.QUEUED, OntologyRunStatus.RUNNING]),
                func.split_part(OntologyBinding.pipeline, "@", 1) == pipeline.partition("@")[0],
            )
            .limit(1)
        )

    def _query_runs(
        self, pipeline: str | None, status: OntologyRunStatus | None, before: int | None, limit: int
    ) -> list[OntologyRun]:
        '''Return the newest matching submissions first, including unfinished work.'''
        query = select(OntologyRun).where(OntologyRun.catalog == self.name)
        if pipeline is not None:
            query = query.join(OntologyRun.binding).where(OntologyBinding.pipeline == pipeline)
        if status is not None:
            query = query.where(OntologyRun.status == status)
        if before is not None:
            query = query.where(OntologyRun.id < before)
        return list(self.db_session.scalars(query.order_by(OntologyRun.id.desc()).limit(limit)))

    # endregion


def get_run_service(db_session: DbSession, bindings: BindingServiceDep, catalog: CatalogServiceDep, policies: RefreshPolicyServiceDep) -> RunService:
    return RunService(db_session, bindings, catalog, policies)


RunServiceDep = Annotated[RunService, Depends(get_run_service)]
