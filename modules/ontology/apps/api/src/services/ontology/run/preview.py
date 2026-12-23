"""Recompute one typed step from the snapshots a run already used."""

from threading import BoundedSemaphore, Timer

import duckdb
from fastapi import HTTPException
from pyiceberg.catalog import Catalog
from pyiceberg.exceptions import NoSuchTableError

from ontology.engines import Local
from ontology.iceberg import projection, resolve, tables
from ontology.mapping import Mapping
from ontology.model import QueryPlan, Run
from ontology.relational import LOCAL_SQL, render
from src.schemas.ontology.run import RowsRead

MAX_INPUT_ROWS = 1_000_000
TIMEOUT_SECONDS = 15
CONFIG = {"threads": 2, "memory_limit": "256MB", "enable_external_access": False}
# Each preview can hold its memory limit, so an API process computes only a few at once.
slots = BoundedSemaphore(2)


def query_step(catalog: Catalog, run_id: int, run: Run, step: str, limit: int) -> RowsRead:
    """Always use the bundled engine. A Spark publication keeps its original output."""
    plan = run.pipeline.query
    if not isinstance(plan, QueryPlan) or step not in {item.id for item in plan.steps}:
        raise HTTPException(404, "Unknown pipeline step")
    if not slots.acquire(timeout=TIMEOUT_SECONDS):
        raise HTTPException(503, "Other previews are still running. Try again shortly.")
    try:
        pins = {name: run.inputs[name] for name in tables(run.binding)}
        columns = projection(catalog, run.pipeline, run.binding, pins)
        if sum(_input_rows(catalog, ref) for ref in pins.values()) > MAX_INPUT_ROWS:
            raise HTTPException(413, "The inputs are too large to preview this step")
        with duckdb.connect(config=CONFIG) as db:
            timer = Timer(TIMEOUT_SECONDS, db.interrupt)
            timer.start()
            try:
                db.execute("SET TimeZone = 'UTC'")
                Mapping(Local(catalog, db)).load(run, columns, validate=False)
                sql = render(plan, run.pipeline.inputs, LOCAL_SQL, step=step)
                result = db.execute(f"SELECT * FROM ({sql}) step ORDER BY ALL LIMIT ?", [limit + 1])
                names = [column[0] for column in result.description]
                rows = [dict(zip(names, row, strict=True)) for row in result.fetchall()]
            finally:
                timer.cancel()
        return RowsRead(run_id=run_id, rows=rows[:limit], truncated=len(rows) > limit)
    except duckdb.InterruptException as error:
        raise HTTPException(504, "This step took too long to preview") from error
    except duckdb.OutOfMemoryException as error:
        raise HTTPException(413, "This step is too large to preview") from error
    except (NoSuchTableError, FileNotFoundError, ValueError) as error:
        raise HTTPException(409, "An input snapshot used by this run is unavailable") from error
    finally:
        slots.release()


def _input_rows(catalog: Catalog, ref) -> int:
    """Read the size from the manifests without opening a data file."""
    return sum(task.file.record_count for task in resolve(catalog, ref).scan(snapshot_id=ref.snapshot_id).plan_files())
