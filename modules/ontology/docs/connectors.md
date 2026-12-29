# Batch connectors

A **connector** is a versioned reader. A **connection** configures that reader for one database or upload channel. Each named **resource** selects an approved table, view or file format. An FDE registers a **sync** that maintains one raw Iceberg dataset from one resource. Multiple mappings can share the last successful snapshot.

FDEs submit files and trigger syncs through the backend API from their editor. SDK and MCP integrations use the same backend boundary. The read-only **Pipelines** UI shows the source, its delivery history and the exact snapshot used by a publication.

The [example registry](../apps/api/examples/registry.connectors.yaml) is ready for local use. The [connected factory demo](../apps/web/README.md#local-factory-demo) shows database tables and file uploads in Pipelines. Static example registries keep their existing Iceberg inputs. Install the same registry on the API and worker. The API creates the PostgreSQL tables on startup. Start the worker after the API is ready.

## Try a CSV upload

From the ontology directory, run an independent development stack. This example uses port 8020 and its own volumes. The API has no authentication yet. Keep access inside a trusted development environment.

```sh
export COMPOSE_PROJECT_NAME=ontology-connectors
export ONTOLOGY_REGISTRY=examples/registry.connectors.yaml ONTOLOGY_PORT=8020
docker compose up -d --build --wait
api=http://127.0.0.1:8020/ontology
curl -fsS "$api/connectors"
curl -fsS "$api/connections/uploads/resources"
curl -fsS -H 'Content-Type: application/json' "$api/syncs" \
  -d '{"name":"inspections","connection":"uploads","resource":"inspections","destination":"raw.inspections"}'

request_id=$(uuidgen)
printf 'id,site,completed_at\ni001,Toledo,2026-01-05T12:00:00Z\n' |
  curl -fsS "$api/syncs/inspections/uploads?request_id=$request_id" \
    -H 'Content-Type: application/octet-stream' --data-binary @-
```

An optional `filename` query parameter supplies a display label of up to 255 characters. The receipt retains its basename and byte size. Older receipts can have null labels and sizes. The upload returns HTTP 202 with the queued run ID. Query its status using `GET /ontology/sync-runs/{id}`. Once the worker reports success, inspect the data.

```sh
curl -fsS "$api/sync-runs?sync=inspections"
curl -fsS "$api/sources/raw.inspections?preview_limit=5"
```

Use the destination name as a table in a [pipeline binding](../README.md#how-an-fde-installs-a-binding). A sync makes a raw source available. A separate mapping run produces an application dataset, object type or link type. Register a sync once. To replace its contents, upload another complete file with a fresh request ID.

## Configure SQL reads

The platform team installs connection details in the registry. Each database URL comes from an environment variable supplied privately to both processes. The example Compose stack needs those variables added to its shared environment for SQL reads. Use a source account restricted to reading the selected relations. Keep credentials out of the registry, requests and logs.

| Connector | Example URL without credentials | Reader |
| --- | --- | --- |
| `postgresql` | `postgresql://db.internal/erp` | psycopg |
| `mssql` | `mssql://db.internal:1433/erp` | pymssql |
| `mysql` | `mysql://db.internal/erp` | PyMySQL |
| `sqlite` | `sqlite:////data/erp.db` | Existing file opened read-only |

For example, add the following entry under the registry’s `connections` key. Give each plant its own connection and secret reference.

```yaml
toledo_erp:
  connector: mssql
  url_env: TOLEDO_ERP_READ_URL
  schema_name: dbo
  resources:
    orders: ProductionOrders
    lots: ProductionLots
```

`GET /ontology/connections` lists installed aliases. `GET /ontology/connections/toledo_erp/resources` uses dlt to inspect the approved relations and return column hints. The final Arrow types are available on the committed source. Register a manual refresh and queue it through the same API as a file sync.

```sh
curl -fsS "$api/syncs" -H 'Content-Type: application/json' \
  -d '{"name":"plant_orders","connection":"toledo_erp","resource":"orders","destination":"raw.plant_orders"}'
curl -fsS "$api/syncs/plant_orders/runs" -H 'Content-Type: application/json' \
  -d "{\"request_id\":\"$(uuidgen)\"}"
```

For periodic SQL reads, include `"interval_seconds": 900` when registering the sync. The first run is due immediately. The minimum interval is 60 seconds. The worker coalesces missed intervals and skips overlap. Files refresh only on upload.

### Load only new rows

A table that only ever gains rows, such as posted invoices, need not be read whole each time. Register its sync with `"mode": "append"` and a `cursor`, a column whose value grows with every new row.

```sh
curl -fsS "$api/syncs" -H 'Content-Type: application/json' \
  -d '{"name":"invoice_lines","connection":"toledo_erp","resource":"invoice_lines","destination":"raw.invoice_lines",
       "mode":"append","cursor":"id","since":{"column":"posted_on","day":"2020-01-01"}}'
```

Each run reads the rows above the highest cursor it already holds. The optional `since` leaves out rows before a first day. A row that changes or disappears after it was read goes unnoticed, so submit a run with `"reload": true` to read everything again.

## Coordinated exports

When a pipeline needs orders and lots from the same point in time, register both syncs without independent schedules. Follow the [extraction group workflow](consistent-ingestion.md#management-api) to schedule a shared SQL read or submit a coordinated set of files. The first complete group makes its inputs eligible for new runs. Existing publications and replays retain their original snapshots.

## Incremental delivery

For an unscheduled, independent source, land a complete baseline first. A producer with an ordered change feed can then [submit change batches](consistent-ingestion.md#producer-api) through the API. The worker keeps a journal in Iceberg. In **Pipelines → Connections**, open the connection and select the resource to inspect its delivery mode, last committed position and individual batch outcomes.

## Runtime and recovery

- **Extraction.** The open-source dlt SQL reader yields Arrow batches. dlt reads UTF-8 CSV with DuckDB type inference and reads Parquet with PyArrow. For identifiers requiring exact types, use typed Parquet or an explicitly cast SQL view. Excel uses openpyxl on one named worksheet or the first worksheet. Excel formulas use saved values. The first row must have distinct text headers.
- **Delivery.** Send one file of up to 32 MiB as the raw request body. The resource sets its format. The API retains originals by checksum under `$ONTOLOGY_HOME/uploads`. Both processes need the same persistent directory, including when Iceberg uses a remote catalog. Workbooks are limited to 128 MiB expanded and one million cells per selected worksheet.
- **Registration.** Sync names and destinations are unique within an installation. Choose a new `raw.<name>` destination outside the registry’s static `tables` list. PostgreSQL stores the immutable sync and the selected connection configuration with its environment variable name. A changed resource definition requires a new sync and destination. Secret values can rotate without changing the definition.
- **Retry.** Reuse the same request ID and bytes if the response is lost. Conflicting reuse and concurrent refreshes return 409. `GET /ontology/syncs` reports the committed checkpoint separately from the latest attempt, along with installation status and the configured file format and worksheet. This inventory reads only the ledger and installation. It never opens SQL connections to the source systems. `GET /ontology/sync-runs` accepts `sync`, `before` and `limit` filters. Failed runs expose a diagnostic and leave the previous checkpoint available.
- **Publication.** A full extraction replaces the complete raw dataset, including source deletions. Keep the same column names, order and compatible types across deliveries. An independent sync can recover its own verified Iceberg commit. An interrupted group rereads every member before advancing any checkpoints. Mappings pin the table UUID and snapshot ID recorded in PostgreSQL. Retain snapshots for replay.
- **Scope.** These connectors implement read-only batch acquisition. Automatic database change capture, source writes, retention cleanup, remote edge collectors and a connector editor remain deferred. FDEs can coordinate with platform engineering for additional readers.
