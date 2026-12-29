# Ontology

A spoke runs a FastAPI service and one or more Python workers. PostgreSQL stores ontology revisions, proposed changes, immutable binding revisions, refresh policies, decision and run history, and the work queue. Raw and published data stay in Iceberg. An installed product defines the data it needs. Each customer maps their datasets and local object types to those requirements.

Read the [implementation plan](PLAN.md) for the full design, ownership boundaries, acceptance cases and remaining work. The [OpenAPI contract](apps/api/openapi.json) describes the HTTP interface. The standalone CLI below remains available for development.

Run Docker Bake from the repository root and Compose from `modules/ontology/`. For Python development, use `modules/ontology/apps/api/`, which contains the worker, examples, migrations and OpenAPI schema. The [web client](apps/web/README.md) lives alongside two independent Python packages. Applications use the [application SDK](apps/sdk/application/README.md) to read data. FDEs use the [management SDK](apps/sdk/management/) to [configure and run pipelines](../../docs/development/ontology-sdk-and-mcp.md).

## Shipyard and the application shell

Open [Data → Ontology](http://127.0.0.1:5391/ontology) in the shell. The [Shipyard deployment](../../deploy/ontology.md) includes a dedicated PostgreSQL database, the API, a worker and the web module. Run `make workspace-spoke` from `../shell` to target the installed service. The [standalone frontend](apps/web/README.md) and local Compose examples use their own data.

For a working lineage graph with source nodes, run the [connected factory demo](apps/web/README.md#local-factory-demo). It reads a mock PostgreSQL ERP and a CSV quality export through the [batch connectors](docs/connectors.md).

## Installation boundary

Each deployment supplies one registry, a dedicated PostgreSQL ledger and an Iceberg catalog or warehouse with its own credentials. Shipyard binds each product to the right Ontology service. The service URL determines the installation. Within that installation a pipeline version identifies a publication, and object type plus reference identifies an object. The browser and application SDK use one installation. The [management SDK and hosted MCP server](../../modules/mcp/README.md) select one named target per session. See [the pipeline workflow](../../docs/development/ontology-sdk-and-mcp.md) for a complete example.

The default [Factory registry](apps/api/examples/registry.yaml) supplies the ERP model used by Shipyard and the shell. [Fleet](apps/api/examples/registry.fleet.yaml) and [Manufacturer](apps/api/examples/registry.manufacturer.yaml) are independent examples. Use separate Compose projects, storage and ports for them. Do not repoint an existing ledger at a different deployment.

### Upgrade from a shared ledger

Drain pending runs, stop old writers and back up PostgreSQL and Iceberg before upgrading. Start the API first, then the worker and products. The [migration](apps/api/migrations/002_single_installation.sql) runs in the API startup transaction. It retains binding, draft and run IDs, snapshot references and publication history. It refuses mixed environments, unfinished runs, or records outside the installed catalog, pipelines or source list. Split mixed histories into independent stores before upgrading. Keep the old backup for rollback because earlier binaries require the previous columns. Standalone SQLite homes also require a single history.

## Manage the ontology

Use [Value Types](docs/value-types.md) to define reusable property semantics, enforce constraints and normalize units through typed pipelines. The example follows a lot weight from grams in an ERP export to kilograms in a published object.

Use [source definitions](docs/source-semantics.md) to record ownership, natural keys, time roles and the business cutoff confirmed for a specific raw snapshot. Use [extraction groups](docs/consistent-ingestion.md#management-api) to publish related raw checkpoints together and trace a report back to the SQL snapshot or file export that supplied it.

For high-frequency changes, use the [producer API](docs/consistent-ingestion.md#producer-api) to submit ordered updates and deletions after an initial full delivery.

The [population guide](docs/ontology-population.md) walks through registering a new file or an approved SQL relation, finalizing a typed pipeline, binding columns and publishing a reviewed result to a logical object. [HTTP integration tests](apps/api/tests/api/test_population.py) exercise the workflow with an initially empty model and pipeline catalog. Use the same API for standalone reports and relationship outputs.

The customer model lives in PostgreSQL. `ONTOLOGY_REGISTRY` still supplies approved tables, connections, pipeline files and runtimes. On the first API start for a catalog, its optional `types` and `links` seed one revision. Later starts ignore those sections. Keep the operator inventory and trusted pipeline files available to both processes. Back up the database before upgrading. Start the new API before the new worker. Earlier runs have a null `ontology_revision` because their definitions cannot be proven retroactively.

The [management plan](docs/ontology-management.md) covers the HTTP workflow. Use a trusted development installation. The author field is self-reported. **Anyone who can reach these routes can currently change the model.** The example below uses the Fleet fixture. It proposes an unbound Part implementing the existing interface, then prints the impact for review.

```python
import httpx

api = httpx.Client(base_url="http://127.0.0.1:8010/ontology/management/")
model = api.get("model").raise_for_status().json()
change = api.post("changes", json={
    "base_revision": model["revision"]["id"],
    "author": "FDE",
    "summary": "Register inspectable parts",
    "edits": {
        "objects": {
            "Part": {
                "implements": "Inspectable@1",
                "properties": {"ref": {"type": "string"}, "label": {"type": "string"}},
            }
        }
    },
}).raise_for_status().json()
path = f"changes/{change['id']}"
review = api.post(f"{path}/validate").raise_for_status().json()
print(review)
```

After inspecting the diff, use the returned version and review token to activate. A conflict requires a fresh review. A successful retry returns the same revision.

```python
if review["review_token"]:
    receipt = {k: review[k] for k in ("version", "review_token")}
    print(api.post(f"{path}/activate", json=receipt).raise_for_status().json())
```

A type can satisfy several interfaces, so applications with different needs can share it. List them all in a later change, for example `"implements": ["Inspectable@1", "Shippable@1"]`. See [the rules for a type in use](docs/ontology-management.md#give-a-type-several-interfaces).

Use `GET /ontology/management/model` to inspect unbound definitions. To bind Part later, propose `{"object_mappings": {"Part": "subjects@1"}}` as edits only if that output actually represents parts. Browse approved outputs with `GET /ontology/pipelines`. To undo a change, submit a new proposal with the current base, author, summary and `restore_revision` in place of `edits`. Validate and activate it through the same operations.

For a live source replacement, follow [Pipeline Changeover](docs/fde-workflows.md#pipeline-changeover). Use the management API to [compare object values](docs/ontology-population.md#compare-object-values) before [reviewing the switch](docs/ontology-population.md#review-and-activate).

## Run the service locally

Run these commands from `modules/ontology/` with Docker Compose. The API listens on loopback at [port 8010](http://127.0.0.1:8010/docs). Set `ONTOLOGY_PORT` before starting to change it. PostgreSQL has no host port. The two named volumes keep the ledger and Iceberg files across restarts.

```sh
export COMPOSE_PROJECT_NAME=ontology-fleet ONTOLOGY_REGISTRY=examples/registry.fleet.yaml
docker compose build api
docker compose up -d --wait --no-build
docker compose exec api python examples/seed.py --home /data
docker compose exec api python examples/demo.py --url http://127.0.0.1:8000
```

The seed command preserves existing tables. The demo creates three binding revisions and three refreshes each time it runs. It polls the worker through the API, prints the reports and follows the subject relationship from each inspection. To run the Manufacturer example, use a different project and port, set `ONTOLOGY_REGISTRY=examples/registry.manufacturer.yaml` and pass `--example manufacturer` to both Python scripts.

```sh
curl -fsS http://127.0.0.1:8010/health
curl -fsS http://127.0.0.1:8010/ontology/objects/Inspection/a/relationships/subject
curl -fsS -H 'Content-Type: application/json' -d '{"fields":["failed_checks"],"equals":{"site":"North"}}' \
  http://127.0.0.1:8010/ontology/publications/failures_by_site@1/query
docker compose logs worker
docker compose down
```

Use this stack in a trusted development environment only. It has a development database password and no authentication. The `#AUTH` integration point is in the [router](apps/api/src/routes/ontology/router.py). The registry limits the sources available to mappings. All callers with network access can reach this installation.

## Ingest SQL tables and files

[Batch connectors](docs/connectors.md) load PostgreSQL, SQL Server, MySQL, SQLite, CSV, Parquet and Excel into raw Iceberg tables. Install the approved connections, register a sync and trigger a full refresh through the API. The [example registry](apps/api/examples/registry.connectors.yaml) includes a local file upload path. Existing Iceberg sources continue to work independently.

## Read publications from a product

Use the [Python SDK](apps/sdk/application/README.md) or the HTTP API. The SDK ships separately from the mapping runtime. The [dashboard and Explorer example](apps/sdk/application/README.md#one-dashboard-and-a-follow-up-analysis) requires an application Contract that provides the seeded publication. Use the same base URL and registration UUID that the deployment supplies to `Ontology()` to verify scoped access over HTTP.

```sh
base="${ONTOLOGY_URL:?}/applications/${ONTOLOGY_APPLICATION_ID:?}/ontology/publications"
curl -fsS "$base"
curl -fsS -H 'Content-Type: application/json' \
  -d '{"group_by":["site"],"aggregates":{"checks":{"op":"sum","field":"failed_checks"}}}' \
  "$base/failures_by_site@1/query"
```

Products query Ontology on demand. A successful refresh already materializes a validated Iceberg output. The API reads that snapshot and releases its PostgreSQL connection before scanning. A product can retain the run ID with its own transactional state. No synchronization worker or product-side replica is needed.

## Application Contracts

[Registrar](../registrar/README.md) registers each application in the spoke and uses the following management routes.

- `GET /ontology/contract-resources` lists published datasets, object types and link types. A link requires both published endpoints. Object and link backing tables stay under their corresponding types.
- `GET /ontology/management/readiness` traces source delivery ages, published snapshots and failed refreshes to affected resources and application capabilities. See [diagnosis and recovery](docs/readiness.md).
- `GET /ontology/contracts` lists saved selections. `GET /ontology/contracts/{application_id}` returns one Contract or JSON null for an instance without a selection.
- `POST /ontology/contracts/validate` checks a proposed selection without saving it. `PUT /ontology/contracts/{application_id}` checks again and saves atomically. Use revision zero to create and the last observed revision to update. A conflict returns 409.
- Each resource has a kind, name and `provided` flag. False records a deliberate exclusion. Omitting the resource leaves it unselected. Providing a link requires both endpoint object types.

Registrar checks the stable registration ID before forwarding a change. A provided choice records a fingerprint of the output schema and its mapping to an object or link. Send the resource's `definition` from discovery to check for changes on save. Older or changed definitions require review. Row refreshes preserve the selection.

Products use `/applications/{application_id}/ontology` as the prefix for publication discovery, query, batch, extract, object types, object reads, relationships, link types and traversal. The [client](apps/sdk/application/README.md) appends `/ontology` itself. Missing or empty Contracts return empty lists. Direct reads of omitted resources return 404, including pinned reads. A Contract lookup outage returns 503. Changes apply to the next request. The installation-wide routes remain available to the editor. Authentication, user identity and service identity are deferred.

### Named application inputs

`ContractWrite` can include `requirements` and `bindings`. The application author names each capability and versions its inputs. FDEs assign resources and columns locally. Each binding records the capability, version, input, provided resource and logical-to-local field map. For example, one local dataset binding could be

```json
{
  "capability": "quality", "version": 1, "input": "inspection_summary",
  "resource": "failures_by_site@1",
  "fields": {
    "site": "site",
    "failed_inspections": "failed_inspections",
    "failed_checks": "failed_checks",
    "checks_with_open_work": "checks_with_open_work"
  }
}
```

Use `POST /ontology/contracts/evaluate` for a read-only check of the entire draft. Save with the same optimistic revision as the resource choices. Send both fields on updates to a mapped Contract. Send `requirements: null` and `bindings: []` to explicitly remove them. Existing resource-only Contracts keep their behavior. The API applies [migration 006](apps/api/migrations/006_contract_inputs.sql) at startup.

A logical name has the form `capability.input@version`. Under `/applications/{application_id}/ontology` the following paths are available.

| Request | Result |
| --- | --- |
| `GET /inputs` | Contract compatibility and the bound, missing, optional or incompatible state of each input |
| `GET /publications` | Provided publications plus projected datasets for ready capabilities |
| `POST /publications/quality.inspection_summary@1/query` | Logical fields, keys and measures. Batch and Arrow extract use the same alias and run pin. |
| `GET /inputs/inspect.subject@2/objects/{ref}` | A projected object with its stable reference, mapped label and declared properties |
| `GET /inputs/inspect.tools@2/links/{ref}` | A page of mapped targets. Use `reverse=true` for the opposite traversal. |

Dataset keys must match the published key. Measures declare both grain and unit. Object inputs declare the exact interface and required string fields `ref` and `label`. Bind `ref` to the stable reference. Use a link for a relationship. Link requirements name source and target object inputs in the same capability and the forward cardinality. See [worked object and link examples](apps/api/tests/api/test_inputs.py).

A required input without a valid assignment disables the capability's mapped reads. Missing optional inputs are allowed. Replacing an input signature requires a new version. Data transformations remain in pipelines. Direct access to independently provided resources remains available after unbinding a named input.

## How an FDE installs a binding

The installation chooses the default compute profile in its [runtime inventory](apps/api/examples/runtimes.yaml). A binding can omit `runtime`. An explicit choice must name an installed, compatible profile. An inventory without a default can use its sole profile or the legacy `local` name. If neither applies, supply a profile explicitly. The binding saves the resolved name, so later default changes affect only new bindings. Runs pin the exact configuration.

Pipeline authoring, schema inference and lineage work even with an empty runtime inventory. New managed versions store typed operations. The worker renders them for the chosen adapter. Trusted SQL files keep their compatibility restrictions. The pipeline catalog reports compatible engines from the deployment inventory, and `GET /ontology/runtimes` reports whether each profile is configured.

1. Install trusted pipeline YAML and the [registry](apps/api/examples/registry.yaml) with the service and worker. The registry supplies the approved operator inventory. Restart both processes after changing that inventory. Use the [management API](#manage-the-ontology) to revise local types and relationships without a restart. Assign a new pipeline version when its definition changes.
2. Inspect `GET /ontology/pipelines`, `/ontology/object-types`, `/ontology/runtimes`, `/ontology/sources` and `/ontology/sources/{table}`. Runtime configuration checks the installed client and endpoint setting. The worker connects to the endpoint during execution.
3. Send a JSON equivalent of [a binding](apps/api/examples/fleet.yaml) to `POST /ontology/bindings/validate`. This checks schema and types and reports missing optional inputs. The worker checks actual keys, references and lookup cardinality during the refresh. A missing optional order source means the count is unavailable.
4. Submit the same document to `POST /ontology/bindings` for an immutable ID. Send `{"binding_id":1,"request_id":"<UUID>"}` to `POST /ontology/runs`. Use the actual binding ID and one fresh UUID per intended request. Reuse the UUID when retrying a lost response. Conflicting reuse returns HTTP 409.
5. Inspect `GET /ontology/runs/{id}` for status, attempts, input snapshots, error, runtime and output. `GET /ontology/runs/{id}/rows` reads a successful result. Snapshot IDs are decimal strings on the wire. Use the latest successful refresh at `GET /ontology/publications/{pipeline}`. POST to its `/query` path for typed selection and aggregation. Pass `run_id` to pin historical reads. Check `truncated` on JSON results, use `/batch` for charts sharing a run, and `/extract` for [bounded Arrow results](apps/sdk/application/README.md#http-contract).
6. POST to `/ontology/runs/{id}/cancel` to prevent publication. The running engine may finish its candidate. POST to `/ontology/runs/{id}/replay` with a new `request_id` and optionally a different `runtime`. Replays retain the original inputs and never replace the current publication. Keep the versioned pipeline installed for replay.

### Inspect a step

A successful run records how many rows each mapped input held and each typed step produced. `GET /ontology/runs/{id}` returns them in `rows`. Installed SQL reports its inputs only. Runs from before this feature omit the field. A counting failure is logged and never fails the run.

`GET /ontology/runs/{id}/steps/{step}/rows?limit=25` computes sample rows from the exact snapshots the run used. It runs DuckDB inside the API, even for a Spark run, with fixed memory and thread limits.

| Status | Meaning |
| --- | --- |
| 404 | The step does not exist, or the pipeline is installed SQL. |
| 409 | The run has not succeeded, or a snapshot it used has expired. |
| 413 | The pinned inputs exceed one million rows, or the step needs too much memory. |
| 503, 504 | Two previews are already running, or this one took longer than 15 seconds. |

Row counts use the new `ontology_run_steps` table. Start the upgraded API, which creates it, before the upgraded worker.

A mapped object type uses a published pipeline that supplies a stable string reference and label. [Inspection](apps/api/examples/observations.yaml) requires an `Inspectable@1` subject. The installed link selects the concrete target. A lookup follows the latest valid publication of each object type. Use run-specific data for historical analysis. The navigation endpoint does not guarantee an atomic revision across different pipelines.

## Object links

A **link type** names a relationship and the roles used to follow it in both directions. A **link** is one pair of object references. The [factory example](docs/links.md) derives a many-to-many relationship between production lots and gauges from inspection records. It also supports the existing single-reference relationship between an inspection and a lot.

Use `GET /ontology/link-types` for discovery and `GET /ontology/objects/{type}/{ref}/links/{role}` for a page of related objects. See [Python traversal](apps/sdk/application/README.md#follow-a-link) and [the read-only graphs](apps/web/README.md#verify-the-mappings).

## Review a mapping before publication

An FDE can save work in progress, inspect sample matches and run a full validation without replacing the current publication. All endpoints below use the `/ontology` prefix. The [interactive docs](http://127.0.0.1:8010/docs) include request schemas.

| Operation | Request | Result |
| --- | --- | --- |
| Save or reopen a draft | `PUT` or `GET /drafts/{pipeline}` | One draft per catalog and pipeline version. Send revision zero on first save, then the returned revision on each edit. HTTP 409 means someone saved first. |
| Check a complete mapping | `POST /bindings/validate` | Check the pipeline definition, runtime and physical types. Return source columns, snapshots and missing optional inputs. |
| Inspect a raw table | `GET /sources/{table}?preview_limit=25` | Read all columns from the registered table at the same snapshot as the schema. A limit of 1 to 25 returns rows and a truncation flag. Omit it for metadata only. |
| Inspect a transformation | `POST /bindings/preview` | Send the complete binding plus an input name and a limit of 1 to 25 rows. Inspect source values, mapped fields, rule paths and matching records. |
| Register a revision | `POST /bindings` | Create an immutable binding ID from a complete mapping. A draft cannot be run directly. |
| Check every row | `POST /runs` with `"kind":"validation"` | Pin inputs, execute the pipeline and verify the persisted result. Inspect it at `GET /runs/{id}/rows`. |
| [Preview refresh impact](docs/refresh-planning.md) | `POST /refresh-policies/preview` | Compare committed checkpoints or simulate changes with explicit binding selections. No jobs are submitted. |
| [Select a binding](docs/refresh-planning.md#select-a-binding) | `PUT /refresh-policies/{pipeline}` | Activate, update or pause with an expected revision. Review existing policies before enabling [on-change or interval execution](docs/refresh-planning.md#enable-automatic-execution). |
| [Inspect selections](docs/refresh-planning.md#inspect-selection-history) | `GET /refresh-policies` and `GET /refresh-decisions?pipeline=…` | Read live readiness, selection changes, interval decisions, automatic run IDs and retry timing. |
| Publish | `POST /runs` with `"kind":"refresh"` or omit the kind | Pin current inputs again, repeat all checks and publish on success. Use a different request UUID for this new operation. |

A draft can omit inputs, tables and columns. Supply each lookup as a complete rule. The optional `base_binding_id` records the saved revision the editor began with. Compare it with the current publication's binding ID before publishing. The draft revision protects concurrent draft saves. It gives no lock on a publication.

```sh
curl -fsS -X PUT -H 'Content-Type: application/json' \
  -d '{"revision":0,"sources":{"inspections":{"table":"raw.inspections"}}}' \
  http://127.0.0.1:8010/ontology/drafts/failures_by_site@1
```

After seeding the example tables, preview the fleet's effective-dated assignment from `modules/ontology/apps/api/` on the host with Python and uv.

```sh
uv run --locked python - <<'PY'
from pathlib import Path
import yaml
from examples.demo import request

body = yaml.safe_load(Path("examples/fleet.yaml").read_text())
body["input"] = "inspections"
url = "http://127.0.0.1:8010/ontology/bindings/preview"
for row in request(url, body)["rows"]:
    print(row["mapped"], row["lookups"][0]["match_count"])
PY
```

The sample shows North for inspection `a` and South for `b`. Removing `fleet_id` from the lookup match exposes two assignments per inspection. A zero count includes nearby candidates with the same keys when available. A count above one indicates ambiguity. A lookup with more than 2,000 candidate records across the sample returns an unknown count and `truncated=true`. Each row includes at most five examples per rule. Only a unique match supplies a mapped value. Preview reads can still scan many files. Compare the returned snapshot IDs at each step if a source changes during review.

### Existing PostgreSQL installations

New databases get the current schema at API startup. The standalone CLI's SQLite ledger needs no changes. For an earlier service database that already contains `ontology_runs` **without** `kind`, stop API and worker processes, back up the database, then run [001_run_kind.sql](apps/api/migrations/001_run_kind.sql) once against that database. It classifies existing rows by their replay parent. Start the API before the workers. Keep the backup until old publications and replays have been checked. Reverting to a release that ignores validation runs can expose an unpublished result, so restore the matching pre-upgrade ledger with that release.

## Run from source

Work from `modules/ontology/apps/api/` in each terminal. Install Python 3.13 and [uv](https://docs.astral.sh/uv/). Set `DATABASE_URL` to a dedicated PostgreSQL database in both terminals. Run the API first so its lifespan creates the initial tables. Run the worker in a second terminal from the same directory with the same configuration.

```sh
export ONTOLOGY_REGISTRY=examples/registry.fleet.yaml
uv sync --locked
uv run python examples/seed.py
uv run uvicorn src.main:app --host 127.0.0.1 --port 8010
# Second terminal
export ONTOLOGY_REGISTRY=examples/registry.fleet.yaml
uv run python -m src.worker
# Third terminal
uv run python examples/demo.py
```

| Setting | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Required for service | PostgreSQL metadata. Both processes use the same database. |
| `ONTOLOGY_REGISTRY` | `examples/registry.yaml` | Paths inside the registry are relative to the registry file. |
| `ONTOLOGY_HOME` | `.ontology` | Shared absolute location for local catalog data. Compose uses `/data`. |
| `ONTOLOGY_CATALOG` | `local` | Use a named PyIceberg catalog for object storage. |
| `SPARK_REMOTE` | Unset | Spark Connect endpoint named by the deployed runtime inventory. Use the Spark extra for each local process. |

The API follows the product layout with [lifespan and health](apps/api/src/main.py), [dependencies](apps/api/src/lib/db/session.py), [models](apps/api/src/models/ontology), [schemas](apps/api/src/schemas/ontology), [routes](apps/api/src/routes/ontology) and [services](apps/api/src/services/ontology). [The worker](apps/api/src/worker.py) uses the same [execution code](apps/api/src/ontology/execution.py) as the CLI.

### Verification

Run from `modules/ontology/apps/api/`. Install the frontend dependencies with `npm --prefix ../web ci` before regenerating the client.

Set `TEST_DATABASE_URL` to a disposable PostgreSQL database with schema creation privileges. Each API test creates its own random schema and deletes only that schema. Without the variable, database tests are skipped. The regular suite supplies isolated test profiles and requires no deployed compute service. It exercises replay and publication behavior using two configurations of the bundled in-process adapter. Live cross-engine verification requires an explicit `--live-runtimes` invocation.

```sh
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked python -c 'import json; from src.main import app; print(json.dumps(app.openapi(), indent=2))' > openapi.json
(cd ../web && npm run generate:api && npm run verify)
```

## Standalone CLI

Install [uv](https://docs.astral.sh/uv/) and run these commands from `modules/ontology/apps/api/`. The default catalog uses SQLite metadata and real Iceberg v2 tables with local Parquet files in `.ontology/`. The same folder holds the run ledger. Keep it at a stable path because the catalog contains absolute file locations. If you already have a local catalog under `modules/ontology/.ontology/`, set `ONTOLOGY_HOME` to its existing absolute path before starting the API or worker. Pass that same path with `--home` for the CLI.

```sh
uv sync --locked
uv run python examples/seed.py
uv run ontology run examples/inspections.yaml examples/fleet.yaml
uv run ontology show failures_by_site@1
uv run python examples/seed.py --home .ontology/mill --example manufacturer
uv run ontology --home .ontology/mill run examples/inspections.yaml examples/manufacturer.yaml
uv run ontology --home .ontology/mill show failures_by_site@1
uv run ontology history
uv run pytest -q
```

The seed script preserves existing tables. It uses synthetic data. The local tests run in temporary directories. Runner and API tests use the profiles supplied by the test fixture. They check input pins, output rows, profile selection and the original publication after replay.

| Site | Failed inspections | Failed checks | Failed checks with open work |
| --- | ---: | ---: | ---: |
| North | 1 | 2 | 1 |
| South | 1 | 1 | 0 |
| Mill | 1 | 1 | null |

The fleet has three orders linked to one check. Its second inspection falls exactly at a depot change. The manufacturer supplies the responsible plant directly and has no orders binding. A null count means the source was unavailable.

## Define a pipeline

A `PipelineDefinition` describes a pipeline. List the YAML files under `pipeline_definitions` in the [registry](apps/api/examples/registry.yaml). The reader accepts the old `contracts` key for existing installations. Use only one key. Previously saved bindings remain readable through the existing PostgreSQL column.

The planned [application data model](../../docs/architecture/ontology.md#contracts) uses `ApplicationRequirements` for an optional declaration of required and optional inputs and `Contract` for one instance's data agreement.

- A product engineer supplies a trusted [pipeline definition](apps/api/examples/inspections.yaml) with an ID, version, supported engines, typed inputs, keys, references, SQL query and typed output. Treat these files as executable code. Keep SQL portable across the engines the product declares.
- An FDE supplies a [binding](apps/api/examples/fleet.yaml) naming physical Iceberg tables and mapping each logical field to a source column. Direct fields supply the full key. A lookup matches source columns to another table using one or more keys. For historical data, the start is inclusive and the end is exclusive. A null end is open. Every lookup must match exactly once per input row.
- Tables use `namespace.table` names. Names in the pipeline definition and binding use lowercase letters, digits and underscores and start with a letter. The supported field types are `string`, `int` (Iceberg int or long), `instant` (timestamp with timezone) and `boolean`. Fields are required unless listed in `nullable`. Declare references in the order of the target's key.
- A missing optional input becomes a typed empty relation. The one-row `availability` relation contains a Boolean for each input. Use it to distinguish missing data from a known zero. A declared source that cannot be read fails the run.

Existing raw Iceberg tables can be bound directly. To create a new raw table from one Parquet file, run `uv run ontology land invoices ./invoices.parquet`. This creates `raw.invoices` and refuses to replace an existing table. Supply complete, mutually consistent source extracts. Snapshot selection is per table and does not coordinate concurrent upstream writes.

### Pipelines written in Python

A definition's `query` can also be a Python plan. The [pipeline SDK](apps/sdk/pipelines/README.md) writes it from typed Polars transforms. It names one image by digest, the project inside it, and each step with its inputs, columns and description. The image runs on the `python` engine.

1. Build an image whose entry point is the SDK's `execute` module and which contains the project. Pass `--provenance=false` to `docker build`. Docker's build record holds the time, and would give unchanged code a new version on every build.
2. Install its pipelines. `uv run ontology install orders:local project:project definitions` writes one file per pipeline to the folder that the registry's `pipeline_definitions` names. An installed version never changes. A pipeline whose image differs gets the next version. Restart the API and worker to read the files, and keep the images for replay.
3. Add a runtime for them.

```yaml
installed:
  image:
    engine: python
    cpus: 2
    memory_gb: 2
    seconds: 300
```

4. Bind and run them through the same endpoints as any other pipeline.

**Kubernetes runs the image in a deployed spoke**, as it runs the platform's own services. That runner is [not built yet](PLAN.md#5-compute-runtimes-and-performance). The current one calls `docker` and is only for development on one machine. Only a worker with `docker` on its `PATH` takes these runs, so in a deployed spoke they stay queued. Never add Docker or its socket to the platform's worker.

The worker checks and stages the bound columns as Arrow files, then starts the image with no network, a read-only root and those files alone. `seconds` limits the image's own work and excludes time spent waiting for a model. The worker applies the usual output checks before it publishes. The first rows and the row count of every step are saved with the run.

| Input name | Binds to |
| --- | --- |
| `raw_orders` | `raw.orders`, a loaded source table |
| `dataset_materials` | `published.materials`, the current result of the pipeline that produces `materials` |
| `previous_materials` | `published.materials` read by its own producer. Empty on the first run, or when the run asks for `"restart": true` |

A run pins the exact upstream run or snapshot behind each input, and a replay reads the same ones. Declared parameters are supplied under `parameters` when a run is submitted and saved with it. The service fills `refreshed_at` itself. A date parameter that defaults to `today` takes the UTC day the run was submitted unless the request supplies one. A refresh policy cannot supply any other parameter and reports `missing_parameter`.

Transforms can [ask a language model](apps/sdk/pipelines/README.md#ask-a-language-model). Name the provider in the registry and set the key on the worker only.

```yaml
models:
  provider: openrouter
  key_env: OPENROUTER_API_KEY
```

Each answer is saved in PostgreSQL under its model, prompt, answer type and question, and is never asked for again. Its row names the model that answered, which can be one of the pipeline's fallbacks. A run whose model cannot be reached is retried later and continues from the answers it already has. A replay needs no key.

### CLI publication and replay

The runner pins the UUID and snapshot ID of each input. It checks types, non-null fields, unique keys, references and lookup coverage. The executor writes a fresh candidate under `derived.run_<id>`. The runner verifies the persisted schema and keys before marking the run successful in SQLite. The current result is the most recently started successful primary run for a catalog and pipeline version. A failure or replay leaves the current result unchanged.

Use the ID printed by a run or listed in `history`. The manifest includes the pipeline definition, binding, selected runtime, engine version, input snapshots and output reference. A replay uses the stored mapping and inputs. The installed runtime supplies the executable version, which can differ from the original.

```sh
uv run ontology describe RUN_ID
uv run ontology replay RUN_ID
uv run ontology preview REPLAY_ID
```

The Python interface is [Runner](apps/api/src/ontology/runner.py). Use `current(pipeline)` to resolve a published output and `read(run, limit=20)` to preview it. For large reads, query the output Iceberg table at the snapshot ID in the manifest. Keep referenced snapshots within the retention window. Replay fails on a replaced table or expired snapshot.

## Object storage

Configure a named [PyIceberg catalog](https://py.iceberg.apache.org/configuration/) outside the project. The name `local` is reserved for the local SQLite catalog. A REST catalog can point to an S3-compatible store. Supply credentials via the spoke environment or secret manager. Grant read access to the required input snapshots and access to create, write and read candidate tables in `derived`.

```sh
uv run ontology --home .ontology/spoke --catalog spoke run examples/inspections.yaml examples/fleet.yaml
uv run ontology --home .ontology/spoke --catalog spoke show failures_by_site@1
```

Use the same catalog and persistent home for every command. Use separate credentials, storage permissions and state directories across trust boundaries.

## Spark Connect

[Runtime inventory](apps/api/examples/runtimes.yaml) is local deployment configuration. The runner requires an explicitly installed runtime that the product supports. It never silently falls back to DuckDB. For an existing Spark Connect endpoint, configure `SPARK_REMOTE` and set the Spark catalog alias in the inventory to the same Iceberg catalog used by PyIceberg. Spark must have its own Iceberg connector and storage access. The server reads pinned snapshots and writes the result directly.

For a local compatibility check, seed the examples first. [spark-local.sh](apps/api/examples/spark-local.sh) starts a loopback-only server on port 16591 and shares the example SQLite catalog. Set `JAVA_HOME` and `SPARK_HOME`, plus absolute paths `ICEBERG_JAR` and `SQLITE_JAR`. Tested with JDK 21, Spark 4.1.4, `iceberg-spark-runtime-4.1_2.13` 1.12.0 and `sqlite-jdbc` 3.49.1.0.

```sh
uv run python examples/seed.py --example fleet
uv run python examples/seed.py --example manufacturer
bash examples/spark-local.sh
```

In a second terminal in this directory, use the Spark extra.

```sh
export SPARK_REMOTE=sc://127.0.0.1:16591
export ONTOLOGY_TEST_HOME="$PWD/.ontology"
uv run --locked --extra spark pytest -q --live-runtimes -k runtime_replay
uv run --locked --extra spark ontology --runtimes examples/runtimes.yaml replay RUN_ID --runtime distributed
```

The opt-in checks write sample runs to the specified test home. Seed Fleet and Manufacturer in that test catalog first. Set `TEST_DATABASE_URL` for the worker check. `ONTOLOGY_TEST_RUNTIMES` can point to a different inventory and `ONTOLOGY_TEST_CATALOG` selects the Iceberg catalog. The deployment default runs first. Set `ONTOLOGY_TEST_REPLAY_RUNTIME` if there are multiple alternatives. The command fails if the profile pair uses the same engine or the requested test home is missing. The old `ONTOLOGY_SPARK_TEST_HOME` variable is also accepted with the flag. Stop the local server with Ctrl+C.

## Operational limits

Each run computes its complete result and stores one Iceberg candidate per attempt. [Automatic execution](docs/refresh-planning.md#enable-automatic-execution) defaults to off. The worker accepts `ONTOLOGY_REFRESH_ON_CHANGE=1` and `ONTOLOGY_REFRESH_INTERVAL=1` independently. When enabled, the worker submits approved policies against committed checkpoints and current endpoint publications through the same queue as manual runs. The worker renews a 90-second lease every 30 seconds. Local lease recovery and [delayed retries](docs/refresh-planning.md#retry-and-restart-behavior) share a limit of three attempts. Ambiguous remote jobs require operator review. A deterministic execution failure requires an explicit new request. A later successful submission remains current if an older worker finishes late. Cancellation prevents publication and leaves the candidate eligible for later cleanup. The CLI's synchronous SQLite history remains independent of PostgreSQL.

Retain all referenced snapshots and the ledger together. Cleanup, incremental ingestion, schema upgrades, external job termination, production access controls, Shipyard provisioning, product integration and application write-back are tracked in the [plan](PLAN.md).
