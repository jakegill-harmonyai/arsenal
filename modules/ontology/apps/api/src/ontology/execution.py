'''Validate a pinned run and leave publication to the caller.'''

import logging

from pyiceberg.catalog import Catalog
from pyiceberg.exceptions import NoSuchTableError

from .container import Ask
from .engines import connect
from .iceberg import pin, projection, resolve, validate_output
from .incremental import PriorResult, difference
from .mapping import Mapping
from .model import Run, Runtime, Snapshot

logger = logging.getLogger(__name__)


def execute_run(
    catalog: Catalog,
    run: Run,
    config: Runtime,
    *,
    endpoints: dict[str, Snapshot] | None = None,
    endpoint_columns: dict[str, str] | None = None,
    prior: PriorResult | None = None,
    verify: Snapshot | None = None,
    ask: Ask | None = None,
) -> int | None:
    '''Only a validated Iceberg table can become a run result.'''
    columns = projection(catalog, run.pipeline, run.binding, run.inputs)
    target = f"derived.run_{run.id}"
    catalog.create_namespace_if_not_exists("derived")
    with connect(config, catalog, ask) as engine:
        run.engine_version = engine.version
        mapping = Mapping(engine)
        if prior:
            try:
                resolve(catalog, prior.output)
                for table in columns:
                    resolve(catalog, prior.inputs[table])
            except (ValueError, FileNotFoundError, NoSuchTableError):
                prior = None
        if prior and engine.version != prior.engine_version:
            prior = None
        affected = mapping.execute(run, columns, target, prior)
        # An image reports the versions it ran with only once it has run.
        run.engine_version = engine.version
        output = pin(catalog, target)
        validate_output(catalog, output, run.pipeline.output)
        engine.scan("_candidate", output, list(run.pipeline.output.fields))
        mapping.validate("_candidate", run.pipeline.output)
        for index, (field, endpoint) in enumerate((endpoints or {}).items()):
            table = f"_endpoint{index}"
            key = (endpoint_columns or {}).get(field, "ref")
            engine.scan(table, endpoint, [key])
            reference = mapping.q(key)
            column = mapping.q(field)
            orphan = engine.first(
                f"SELECT c.{column} FROM _candidate c LEFT JOIN {table} e ON c.{column} = e.{reference} WHERE e.{reference} IS NULL LIMIT 1"
            )
            if orphan:
                raise ValueError(f"Unknown object reference in {field}: {orphan[0]}")
        if verify:
            engine.scan("_expected", verify, list(run.pipeline.output.fields))
            fields = ", ".join(map(mapping.q, run.pipeline.output.fields))
            for left, right in (("_expected", "_candidate"), ("_candidate", "_expected")):
                if engine.first(f"SELECT 1 FROM ({difference(left, right, fields)}) mismatch LIMIT 1"):
                    raise ValueError("Full replay differs from the original result")
        try:
            run.rows = mapping.count(run)
        except Exception:
            # The validated output stands on its own. These figures only annotate the graph.
            logger.warning("Row counts unavailable for run %s", run.id, exc_info=True)
    run.output = output
    return affected
