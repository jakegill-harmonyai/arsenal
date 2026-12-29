'''Process queued mapping runs outside the API request lifecycle.'''

import logging
import os
from threading import Event, Thread
from time import sleep

from pyiceberg.exceptions import NoSuchTableError, ServiceUnavailableError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ontology.execution import execute_run
from ontology.iceberg import raw_tables, tables
from ontology.model import PythonPlan
from src.lib.db.installation import check_worker_schema
from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.models.ontology.model import OntologyRun
from src.models.ontology.population import Candidate
from src.models.ontology.values import CandidateRules
from src.schemas.ontology.values import FieldRule
from src.services.ontology.ingestion import worker as ingestion
from src.services.ontology.ingestion.inventory import registered_sources
from src.services.ontology.ingestion.profiles import with_connections
from src.services.ontology.management.store import installed
from src.services.ontology.management.validation import projection_rules, validate_output_values
from src.services.ontology.refresh.worker import reconcile_once
from src.services.ontology.run.answers import Answers
from src.services.ontology.run.attempt import LEASE, RunAttempt, RunAttemptService
from src.services.ontology.run.openrouter import OpenRouter

logger = logging.getLogger(__name__)


def renew_lease(attempt: RunAttempt | ingestion.SyncAttempt, stop: Event) -> None:
    '''Long computations retain their claim while the worker is alive.'''
    while not stop.wait(LEASE.total_seconds() / 3):
        try:
            with Session(get_engine()) as session:
                if isinstance(attempt, ingestion.SyncAttempt):
                    if not ingestion.renew(session, attempt):
                        return
                elif not RunAttemptService(session, attempt.manifest.catalog).amend_run_lease_until(attempt):
                    return
        except SQLAlchemyError:
            logger.exception("Lease renewal failed for run %s", attempt.run_id)


def execute_attempt(installation: Installation, attempt: RunAttempt) -> bool:
    '''Reject changes to the installed pipeline definition, runtime or approved sources.'''
    run = attempt.manifest
    stop = Event()
    heartbeat = Thread(target=renew_lease, args=(attempt, stop), daemon=True)
    heartbeat.start()
    affected = None
    failure = None
    transient = False
    try:
        with Session(get_engine()) as session:
            installation = installed(session, installation, attempt.ontology_revision)
            original = session.get(OntologyRun, attempt.run_id)
            while original.replay_of is not None:
                original = session.get(OntologyRun, original.replay_of)
            candidate = session.get(Candidate, original.id)
            endpoints = candidate.endpoint_keys if candidate else installation.link_endpoints(run.pipeline.identifier)
            if candidate:
                frozen = session.get(CandidateRules, original.id)
                rules = {name: FieldRule.model_validate(rule) for name, rule in frozen.rules.items()} if frozen else {}
            else:
                rules = projection_rules(installation, run.pipeline.identifier)
        config = installation.runtimes.resolve(run.runtime, run.pipeline)
        if config.model_dump() != attempt.runtime_config:
            raise ValueError("Installed runtime configuration changed")
        if installation.pipeline_definitions.get(run.pipeline.identifier) != run.pipeline:
            raise ValueError("Installed pipeline changed")
        if set(raw_tables(run.binding)) - registered_sources(installation):
            raise ValueError("Source is no longer registered")
        keys = {field: f"link:{field}:{parent}" for field, parent in endpoints.items()}
        columns = {field: installation.pipeline_definitions[parent].output.key[0] for field, parent in endpoints.items()}
        if set(run.inputs) != set(tables(run.binding)) | set(keys.values()):
            raise ValueError("Installed link endpoints changed")
        ask = None
        if isinstance(run.pipeline.query, PythonPlan):
            ask = Answers(attempt.run_id, run.pipeline.query.models, OpenRouter(installation.models.key_env) if installation.models else None)
        affected = execute_run(
            installation.catalog, run, config, endpoint_columns=columns,
            endpoints={field: run.inputs[key] for field, key in keys.items()}, prior=attempt.prior, verify=attempt.verify, ask=ask,
        )
        validate_output_values(installation.catalog, run, rules)
    except NoSuchTableError:
        failure = "Source table unavailable"
    except (TimeoutError, ConnectionResetError, ConnectionAbortedError, ServiceUnavailableError) as error:
        transient = True
        failure = f"Temporary execution failure ({type(error).__name__})"
    except ValueError as error:
        failure = str(error)[:1024]
    except Exception as error:
        logger.exception("Execution failed for run %s", attempt.run_id)
        failure = f"Execution failed ({type(error).__name__})"
    finally:
        stop.set()
        heartbeat.join()
    with Session(get_engine()) as session:
        return RunAttemptService(session, installation.name).end_run(attempt, failure, transient=transient, affected=affected)


def sync_once(installation: Installation) -> bool:
    with Session(get_engine()) as session:
        installation = with_connections(session, installation)
    if not installation.connections:
        return False
    attempt = ingestion.claim(installation)
    if attempt is None:
        return False
    stop = Event()
    heartbeat = Thread(target=renew_lease, args=(attempt, stop), daemon=True)
    heartbeat.start()
    try:
        ingestion.execute(installation, attempt)
    finally:
        stop.set()
        heartbeat.join()
    return True


def _mapping_once(installation: Installation) -> bool:
    '''Release the queue transaction before starting compute.'''
    with Session(get_engine()) as session:
        attempt = RunAttemptService(session, installation.name).amend_run_running()
    if attempt is None:
        return False
    if not execute_attempt(installation, attempt):
        logger.warning("Discarded result for run %s after losing the lease", attempt.run_id)
    return True


def _enabled_modes() -> frozenset[str]:
    return frozenset(mode for mode in ("on_change", "interval") if os.getenv(f"ONTOLOGY_REFRESH_{mode.upper()}") == "1")


def _plan_refreshes(installation: Installation, stop: Event, modes: frozenset[str]) -> None:
    """Keep planning independent of long-running syncs, local computation and remote jobs."""
    while not stop.is_set():
        try:
            reconcile_once(installation, modes=modes)
        except Exception:
            # The batch rolled back. Leave the existing queues available and try again next pass.
            logger.exception("Could not reconcile refresh policies")
        stop.wait(1)


def run_once(installation: Installation) -> bool:
    """Plan if enabled and process at most one queued job for callers driving the worker manually."""
    if modes := _enabled_modes():
        reconcile_once(installation, modes=modes)
    return _mapping_once(installation) or sync_once(installation)


def main() -> None:
    '''Resume polling after temporary database failures.'''
    logging.basicConfig(level=logging.INFO)
    installation = Installation(seed=False)
    stop = Event()
    modes = _enabled_modes()
    planner = Thread(target=_plan_refreshes, args=(installation, stop, modes), daemon=True)
    try:
        check_worker_schema(get_engine())
        if modes:
            planner.start()
        while True:
            try:
                worked = sync_once(installation)
                if not _mapping_once(installation) and not worked:
                    sleep(1)
            except SQLAlchemyError:
                logger.exception("Could not access the run queue")
                sleep(5)
    finally:
        stop.set()
        if planner.is_alive():
            planner.join()
        get_engine().dispose()


if __name__ == "__main__":
    main()
