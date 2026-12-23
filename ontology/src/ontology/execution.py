'''Validate a pinned run and leave publication to the caller.'''

from pyiceberg.catalog import Catalog

from .engines import connect
from .iceberg import pin, projection, validate_output
from .mapping import Mapping
from .model import DuckDB, Run, Snapshot, Spark


def execute_run(
    catalog: Catalog,
    run: Run,
    config: DuckDB | Spark,
    *,
    endpoints: dict[str, Snapshot] | None = None,
    endpoint_columns: dict[str, str] | None = None,
) -> None:
    '''Only a validated Iceberg table can become a run result.'''
    columns = projection(catalog, run.pipeline, run.binding, run.inputs)
    target = f"derived.run_{run.id}"
    catalog.create_namespace_if_not_exists("derived")
    with connect(config, catalog) as engine:
        run.engine_version = engine.version
        mapping = Mapping(engine)
        mapping.execute(run, columns, target)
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
    run.output = output
