# Ontology Python SDK

Use this read-only HTTP client from a product backend. Each request reads a publication in the spoke. The SDK holds no replica and needs no database, Iceberg catalog or storage credentials.

## Select a Contract

For product reads, construct `Ontology(f"{base_url.rstrip('/')}/applications/{application_id}")` with the registered application UUID from Registrar. The client appends `/ontology`. Use the installation URL alone for the installation-wide examples below.

## Install and connect

From the `modules/ontology/` directory, use `uv pip install ./apps/sdk` in the consuming environment. For Arrow extraction use `uv pip install './apps/sdk[arrow]'`. To build a distributable wheel run `uv build --wheel apps/sdk`. Python 3.11 or later is required.

The following example uses the [local demo](../../README.md#run-the-service-locally) with the API still running. Set `ONTOLOGY_URL` to the service base URL, for example `http://127.0.0.1:8010`. The client adds `/ontology`. Reuse a client across requests and close it at shutdown. You can supply an existing `httpx.Client` with `client=` and manage its lifetime yourself.

Install `./apps/sdk[analytics]` for the optional [PostgreSQL adapter](src/ontology_sdk/analytics.py). A request-scoped `PublicationSource` supplies a typed SQLAlchemy select. Bind its `parameter` to `records()` only at execution. This reads the complete pinned Arrow result once and leaves rows out of compiled SQL. Use the HTTP query operations directly for supported aggregations.

The service currently assumes a trusted development environment. Configure the service URL once per installation. Caller authorization remains deferred.

## Follow a link

Use the [factory installation](../../docs/links.md). The client discovers both directions of a relationship with `link_types()`. The same paged call handles join tables and foreign keys.

```python
from ontology_sdk import Ontology

with Ontology("http://127.0.0.1:5391/products/ontology/api") as ontology:
    link = next(item for item in ontology.link_types() if item.name == "InspectedWith")
    cursor = None
    lots = []
    while True:
        page = ontology.linked_objects(link.target, "G-MCH-C01-1", link.reverse, cursor=cursor)
        lots.extend(item.ref for item in page.items)
        if not page.has_more:
            break
        cursor = page.next_cursor
    assert len(lots) == 60
```

## One dashboard and a follow-up analysis

Discover the published fields, measures, key and run ID. Choose a run once for a dashboard. Each named chart executes against that recorded snapshot. This example counts failed checks at each depot and reports the number of sites in the same HTTP request.

```python
import os

from ontology_sdk import Ontology

with Ontology(os.environ["ONTOLOGY_URL"]) as ontology:
    dataset = next(d for d in ontology.datasets() if d.pipeline == "failures_by_site@1")
    sites = ontology.publication(dataset.pipeline, run_id=dataset.run_id)
    charts = sites.batch({
        "by_site": {
            "group_by": ["site"],
            "aggregates": {"checks": {"op": "sum", "field": "failed_checks"}},
        },
        "site_count": {"aggregates": {"sites": {"op": "count"}}},
    })
    print(charts["by_site"].complete())
    print(charts["site_count"].complete())
    run_id = charts["by_site"].run_id
```

An Analytics link to Explorer can carry the pipeline, run ID and filters. Resolve the service URL from the product's deployment configuration. The following request uses the same run even if a newer one is now current.

```python
with Ontology(os.environ["ONTOLOGY_URL"]) as ontology:
    sites = ontology.publication("failures_by_site@1", run_id=run_id)
    north = sites.extract(fields=["site", "failed_checks", "checks_with_open_work"], equals={"site": "North"})
    print(north.run_id, north.snapshot_id, north.table.to_pylist())
```

The original fleet fixture returns two failed checks at North, one with open work. Pass `north.table` to the sandbox for the active computation. Persist the query and run reference with the conversation. Repeating the selection requires the original snapshot to remain available.

Omit `run_id` to resolve the latest successful refresh on each call. Use `sites.query(fields=["site"], filters=[{"field": "failed_checks", "op": "gt", "value": 1}])` for a JSON selection. `Rows.complete()` raises `ValueError` on truncated previews. For intentional previews inspect `rows` and `truncated` directly.

For current object navigation, call `ontology.get_object("Inspection", "a")` or `ontology.related_object("Inspection", "a", "subject")` within the client context. These resolve the latest published types independently. Only reads on a single publication support a shared run pin.

## HTTP contract

All paths below start at `/ontology/publications`. The selected binding pins a `PipelineDefinition`. Dataset discovery omits mapping code, raw input locations and executable queries.

| Path | Behavior |
| --- | --- |
| `GET` on the collection | List the latest successful refresh per pipeline with output schema, measures, relationships and publication identifiers. |
| `POST /{pipeline}/query` | Project rows or group and aggregate the filtered snapshot. Return `run_id`, `rows` and `truncated`. The default is 50 rows or groups, maximum 500. |
| `POST /{pipeline}/batch` | Submit `queries` keyed by 1 to 16 chart names with one optional top-level `run_id`. A failed chart fails the whole request. The server resolves the publication once and evaluates each chart independently. |
| `POST /{pipeline}/extract` | Return a complete selection in Arrow IPC stream format with `X-Ontology-Run-Id` and `X-Ontology-Snapshot-Id`. The server buffers the response in memory to check completeness before sending it. |

Each POST accepts an optional positive `run_id`. A pin must identify a successful refresh of the same versioned pipeline in this installation. Validation and replay outputs remain separate. HTTP 404 means no matching publication. HTTP 409 indicates an unavailable snapshot. The SDK raises `httpx.HTTPStatusError` on HTTP failures and never substitutes a different run.

- **Selection.** `fields` selects up to 100 unique output columns. `equals` and `filters` combine with AND. `eq` and `ne` accept matching scalar types. `lt`, `lte`, `gt` and `gte` accept integers or ISO timestamps with offsets.
- **Grouping.** Use `aggregates` and optional `group_by` instead of `fields`. Group by up to ten non-measure columns. Name up to twenty outputs. `count` counts published rows. `count_distinct` counts unique non-null field values. `min` and `max` take a field. `sum` accepts a declared integer measure and returns null if any contributing value is unavailable. Only sum disjoint groups. The API cannot recover distinct underlying objects from overlapping summary rows.
- **Limits.** Filtering precedes aggregation. The JSON limit applies to the result. Extracts accept projection and filters, with a maximum of 100,000 rows and 32 MiB of encoded data. A lower `limit` is a completeness requirement. Oversized extracts return HTTP 413. Narrow the selection or request an aggregate. Invalid fields, operators and combinations return HTTP 422.

See the [OpenAPI document](../api/openapi.json) for the full request types. Analytics and Explorer illustrate the intended callers. Their integration is separate from this package.
