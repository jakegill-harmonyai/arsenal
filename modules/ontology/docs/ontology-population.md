# Populate an ontology through the management API

An FDE can register sources, define a typed pipeline, bind it to raw Iceberg columns and activate reviewed objects and links through HTTP. PostgreSQL owns the drafts, versioned definitions, field assignments and publication selections. The API and workers resolve those records on demand. No restart is needed after a definition change. The UI stays read-only. The [SDK and MCP plan](../../../docs/development/ontology-sdk-and-mcp.md) covers Python and VS Code authoring. Repository-based deployment remains deferred.

Start the upgraded API before workers. The existing ledger bootstrap creates the additional tables. Keep trusted pipeline files for versions that still depend on them. Use a trusted installation with isolated storage. Management access currently allows anyone who can reach the service to change the model and read source data.

## Register a source

All paths in this guide are relative to `/ontology`. Skip this step for an existing raw table. The [ingestion API](connectors.md) continues to own deliveries, checkpoints and failed imports.

1. For a file, send `{"name":"incoming"}` to `POST /management/connections`. Send `{"name":"lots","format":"csv"}` to `POST /management/connections/incoming/resources`. Parquet and XLSX are also supported. Supply `sheet` only for XLSX.
2. For SQL, list `GET /management/profiles` and `GET /management/profiles/{profile}/relations`. Create the connection with `{"name":"incoming","profile":"factory"}` and register `{"name":"lots","relation":"incoming_lots"}` using a returned identifier. Existing PostgreSQL and SQL Server connections allow only their configured resource names. An operator can also enable discovery of every table and view in one approved schema with the following registry entry.

```yaml
sql_profiles:
  factory:
    connector: postgresql
    url_env: ERP_READ_URL
    schema_name: approved_exports
```

3. Register `POST /syncs` with `{"name":"lots","connection":"incoming","resource":"lots","destination":"raw.imported"}`. Upload raw bytes with `POST /syncs/lots/uploads?request_id={uuid}` and content type `application/octet-stream`, or submit `{"request_id":"<uuid>"}` to `POST /syncs/lots/runs` for SQL. Poll `GET /sync-runs/{id}` until it succeeds. Substitute `raw.imported` for `raw.erp_lots` below.
4. List aliases and versions with `GET /management/connections`. Before a sync exists, replace a resource by sending its current `expected_version` with the new resource definition, or retire it with `POST /management/connections/{name}/resources/{resource}/retire` and `{"version":1}`. Once a sync owns a resource, create a new resource and destination for a replacement. This preserves the original checkpoint and replay history.

The operator supplies credentials and network access. The API accepts neither connection strings nor environment names. Changing an approved profile can invalidate dependent resources. Register replacements and review the new bindings before switching.

## The first acceptance test

Use a clean installation with a deployment-supplied execution profile and [factory raw lots](../apps/api/examples/erp/seed.py). Omit seeded types, links and pipeline definitions. Keep the existing operator inventory for this first test. All subsequent calls are relative to `/ontology`. The [integration tests](../apps/api/tests/api/test_population.py) include complete request bodies and failure cases.

1. Inspect `GET /sources/raw.erp_lots?preview_limit=5` and `GET /management/model`. Record the current model revision.
2. Use the existing change workflow to define `Lot@1` and an unbound `ProductionLot` implementing it with a string key `lot_number`, string title `description` and integer `quantity`. Confirm the definition exists while object reads remain unavailable.
3. Create and finalize `lots@1` with one typed input and a projection. Choose only three ERP columns. The other raw columns stay in Iceberg.
4. Use `POST /bindings/preview`, `POST /bindings/validate` and `POST /bindings` to map the input to the source. Retain the binding ID.
5. Propose the output mapping below against the current revision. Run the candidate on pinned snapshots. Inspect its rows and validation results before activation.
6. Validate and activate the reviewed change. Read `GET /objects/ProductionLot/LOT-8000`. Compare the key, title and quantity with the source row. Confirm that supplier and warehouse fields are absent.
7. Restart API and worker with only the operator inventory. Repeat the read, refresh after a source change and replay the first run. The old result must remain reproducible for the retention period.

| Raw column | Bound input field | Pipeline output | Logical property | Existing object response |
| --- | --- | --- | --- | --- |
| `lot_no` | `lots.number` | `number` | `lot_number` | `ref` |
| `lot_label` | `lots.label` | `label` | `description` | `label` |
| `units` | `lots.units` | `units` | `quantity` | `properties.quantity` |

The source binding handles ERP column names. The pipeline derives and validates an output relation. The ontology mapping assigns business meaning. An application Contract independently selects the resulting resource. A standalone report such as Failures by site can use the pipeline machinery without registering an object.

## Delivery order

The sections below retain the design and acceptance criteria. The HTTP workflow and available operations describe the current implementation. Release checks also cover future operational work.

### 1. Persist and execute one managed projection

Add a spoke-local pipeline catalog alongside the existing trusted inventory. Preserve the current identifiers and behavior of installed pipelines. Reject collisions between managed and installed IDs. Keep pipeline version, editable draft version, ontology revision, binding ID and run ID distinct.

- Store stable pipeline IDs, draft versions, immutable published versions, typed inputs, output fields, operations and dependencies in PostgreSQL. Use relational keys for members and references. Store operation-specific settings only where needed. Include the compiler version and a deterministic fingerprint in each executable version.
- Begin with a projection over one named input. Derive the output schema and check the output key. Reject unknown inputs, duplicate aliases, unsupported types and unresolvable references. Defer physical table and runtime selection to the binding.
- Resolve a pipeline ID through one shared catalog for [validation](../apps/api/src/services/ontology/catalog/service.py), [ontology resolution](../apps/api/src/services/ontology/management/resolve.py), refresh planning, worker execution and replay. Key caches by catalog and immutable version. A new pipeline must be discoverable before it belongs to an ontology revision.
- Compile typed operations into the existing [execution path](../apps/api/src/ontology/mapping.py) on the server. Public requests carry structured operations. Keep SQL text, Python, arbitrary paths and executable plugins outside the write contract. The installation determines which profiles are available. Exercise the same fixtures with the [optional live replay check](../README.md#spark-connect) when qualifying an adapter.
- Save the exact executable definition with the immutable binding. Retain old versions for pinned work. Require a new version for changed logic. Check bindings, mappings and refresh policies before retirement. Block new assignments to retired versions and preserve historical reads.

For example, this request to `POST /management/pipeline-drafts` describes the lot projection. Finalization assigns an immutable version. The binding API separately maps `number` to `lot_no`, `label` to `lot_label` and `units` to `units` on `raw.erp_lots`.

```json
{
  "name": "lots",
  "inputs": {
    "lots": {
      "fields": {"number": "string", "label": "string", "units": "int"},
      "key": ["number"]
    }
  },
  "steps": [
    {"id": "selected", "operation": "project", "input": "lots", "fields": ["number", "label", "units"]}
  ],
  "output": {"step": "selected", "key": ["number"]}
}
```

**Gate.** From HTTP, create `lots@1`, bind it and run a validation with the existing queue. Inspect three projected columns through `GET /runs/{id}/rows`. Repeat after restarting a worker that has no customer pipeline file. Confirm a rejected draft never becomes executable.

### 2. Map output fields explicitly

Extend the existing change-set schema. Keep the current string mapping as the legacy identity mapping. Preserve its fingerprints and serving behavior. An explicit mapping inside `edits` uses property IDs as keys and output columns as values.

```json
{
  "object_mappings": {
    "ProductionLot": {
      "pipeline": "lots@1",
      "binding_id": 42,
      "fields": {
        "lot_number": "number",
        "description": "label",
        "quantity": "units"
      }
    }
  }
}
```

The example assumes the binding API returned ID 42. Persist assignments by revision, type and property. Verify the binding belongs to the same catalog and pipeline version. Resolve key, title, field type, nullability, interface guarantees and units where applicable. Require every declared property to be supplied in the first release. Reject implicit lossy casts. Validate uniqueness and required values over the full candidate.

Translate the logical key and title to the current object response at the serving boundary. Derive the served interface from the object definition. Use the same projection for object lookup, link traversal, application reads, Contract discovery and schema fingerprints. Keep unmapped columns private to the pipeline. Preserve standalone datasets as separate publications.

**Gate.** The object supplies the interface and the pipeline supplies the columns. Missing columns, nullable keys, duplicate identities and incompatible property types identify the offending member. A display label edit preserves identity.

### 3. Validate and activate the exact result

Use the current proposal, review token and activation transaction. A saved pipeline version is available for binding. It grants no application access. Saving a binding or finishing a candidate run leaves current reads unchanged.

1. Queue a validation against a specific proposal version and base revision. Resolve the proposed mappings in isolation, including endpoints that are absent from the active ontology. Pin the binding, pipeline fingerprint, runtime, table UUIDs, Iceberg snapshots and any endpoint publications.
2. Reuse the run queue, worker, lease handling, cancellation, output validation and row previews. Store the candidate output separately from current publications. Return field paths, failure reasons and affected applications in the review.
3. Extend the validation request to select successful candidate run IDs. Include the successful run ID, exact output snapshot, mapping and expected current publication in the reviewed selection and its token. Recheck draft version, base revision, dependencies, retained evidence, active refresh policy and Contract selections at activation. An edited draft invalidates its evidence. A new source checkpoint can be handled by the next refresh. Never silently substitute newer data for reviewed evidence.
4. Commit the ontology revision and a pointer to the validated output in one PostgreSQL transaction. Write Iceberg data before this transaction. A failure leaves the previous pointers intact. Retry with the same request identity. Do not rerun the computation or reclassify the validation run as a refresh.
5. For managed outputs, use the selected publication consistently in [current reads](../apps/api/src/services/ontology/publication/service.py), [link pins](../apps/api/src/services/ontology/publication/pins.py), application discovery and [refresh planning](../apps/api/src/services/ontology/refresh/service.py). Later successful refreshes can advance the pointer only for the current binding and selection generation. A late run from an older selection must never win. Keep legacy publication behavior during migration.

**Gate.** Complete the first acceptance test. Race two activations, change a Contract after review, interrupt the pointer transaction and finish an old refresh late. Prove that failed attempts preserve the prior object and application results. Restoring a model checks retained dependencies. The review lists the exact retained runs selected for restoration.

### 4. Remove per-source deployment edits

This work can proceed alongside the first three steps once the source identity and binding contract are agreed.

- **Files first.** Let an FDE register a named upload resource with CSV, Excel or Parquet settings on an installed file connector. Use the existing sync and upload endpoints. Retain delivery receipts and raw snapshots. Test a source name and worksheet absent from every registry.
- **SQL next.** Allow an FDE to select an approved connection profile, discover permitted relations and register one as a resource. Start with PostgreSQL and SQL Server. Keep credentials and network access with the operator. The API accepts approved profile IDs. It cannot select arbitrary environment variables, filesystem paths, hosts or SQL statements.
- Persist connection and resource versions in the spoke. Resolve them identically in [ingestion inventory](../apps/api/src/services/ontology/ingestion/inventory.py) and the worker. Keep current sync IDs, checkpoint ownership and immutable source selections. A resource change creates a reviewed replacement. Pause or retire only after checking active syncs, bindings and policies.

**Gate.** Run the same lot workflow from a new CSV and a permitted SQL table without editing the registry. Denied resources, failed uploads and incompatible schema changes leave the last committed source and object publication intact. A brand-new network route, credential or connector implementation remains platform work.

### 5. Extend transformations and links

Add operations against actual demand in the [ERP fixture](../apps/api/examples/erp/seed.py). Start with trimming padded material descriptions, explicit casts and filtering. Then join inspections to lots, use the existing effective-dated lookup rules where applicable, and deduplicate lot and gauge pairs. Add grouping and aggregates for standalone reports. Derive column lineage from the operation graph for read-only Pipelines.

Validate field references, acyclic execution dependencies, join multiplicity, null behavior and output grain. For foreign-key links, validate references against the actual target publication. For pair outputs, require distinct source and target columns, unique pairs and zero orphans. Pin both endpoint publications. Activate dependent changes together when their prior and new outputs cannot safely mix.

**Gate.** Create and traverse `Inspection.subject` and `InspectedWith` in both directions using HTTP alone. Repeat a measurement without duplicating a pair. Reject missing endpoints. Confirm the [factory link counts](links.md) and keep Failures by site outside the ontology.

## HTTP workflow

Use `GET /management/model` for the base revision. On a clean installation, the following proposal defines an unbound type. Replace the revision with the returned ID and submit to `POST /management/changes`.

```json
{
  "base_revision": 1,
  "author": "fde",
  "summary": "Define the production lot",
  "edits": {
    "interfaces": {"Lot@1": {"properties": {"lot_number":{"type":"string"},"description":{"type":"string"},"quantity":{"type":"int"}}}},
    "objects": {"ProductionLot": {
      "implements": "Lot@1", "key": "lot_number", "title": "description",
      "properties": {"lot_number":{"type":"string"},"description":{"type":"string"},"quantity":{"type":"int"}}
    }}
  }
}
```

1. Call `POST /management/changes/{id}/validate`. Inspect `issues` and the impact list. For a valid metadata change, post the returned `version` and `review_token` to `/management/changes/{id}/activate`. Read the new revision ID.
2. Create the draft from the projection above. Validate it with an empty POST and finalize it with the returned `version` and `review_token`. Inspect the immutable version and derived field lineage with `GET /management/pipelines/lots@1`.
3. Submit the following body to `POST /bindings/validate` and `POST /bindings`. Add `"input":"lots"` to the same body for `POST /bindings/preview`.

```json
{"pipeline":"lots@1","sources":{"lots":{"table":"raw.erp_lots","columns":{"number":"lot_no","label":"lot_label","units":"units"}}}}
```

4. Create a second change with the new base revision. Put the explicit mapping shown above in `edits`, using the saved binding ID. Submit `{"version":1,"request_id":"<uuid>"}` to `POST /management/changes/{id}/runs` with a fresh UUID. A retry of that request returns the same run IDs for the draft version. Poll `GET /runs/{run_id}` and inspect `GET /runs/{run_id}/rows`. For dependent links, submit a new request UUID when the endpoint candidates have succeeded. Each request queues the next available outputs. A cycle fails validation.
5. Send the collected IDs as `{"run_ids":{"lots@1":17}}` to the change validation route, replacing 17 with the actual run ID. Without an explicit selection the service checks the latest candidate for each required output. Send `version`, `review_token` and the reviewed `run_ids` to activation. The result is immediately readable at `GET /objects/ProductionLot/LOT-8000`. A product still needs an explicit Contract selection.
6. A replacement binding requires a new review. Keep compatible selections and schedules active during validation. Review the proposed transfers before activation. An edited draft needs new candidates. A newer raw upload leaves the reviewed result unchanged until a separate refresh. A changed publication invalidates stale evidence.

## Change a live mapping

For a short example, see [Pipeline Changeover](fde-workflows.md#pipeline-changeover). Use the same change, candidate run, validation and activation endpoints as for an initial mapping. Keep the public object or link identifier. Supply the replacement binding and field assignments. A different pipeline version can supply the same logical resource.

### Compare object values

After all candidate runs succeed, send a read-only request to `POST /ontology/management/changes/{id}/compare`. Choose an object type with a live publication and a proposed replacement. Use the draft version and candidate IDs from your change.

```json
{
  "version": 1,
  "object_type": "ProductionLot",
  "run_ids": {"sap_lots@1": 47},
  "properties": ["quantity"],
  "sample_refs": ["LOT-8000", "LOT-8001"]
}
```

The service matches the logical key on both snapshots. For example, `quantity` may come from the old output's `units` column and the replacement's `pieces` column. If lot 8000 changes from 52 to 5,200, check the units with the customer. A difference alone cannot establish which value is correct.

- `added`, `removed`, `changed` and `unchanged` cover the full snapshots. Only selected properties affect whether a matching object counts as changed. The per-property counts exclude additions and removals. An empty value differs from zero.
- Omit `properties` to compare all non-key properties. Select up to 64 by ontology name. A selected property must have the same type on both sides. The identity property must stay the same.
- Omit `sample_refs` for up to ten examples, with differences first. Supply up to 25 distinct references for specific records in request order. `unmatched_refs` lists references absent from both snapshots. The sample never limits the counts.
- The comparison reads the selected output columns across both snapshots. It works before Contract approval, including when lost IDs would block activation. It leaves the publication, draft, schedules and Contracts unchanged.

Send the returned `evidence` object as the entire validation body. It includes the candidate `run_ids` and the `previous_runs` seen during comparison. If either side changes, review the new pair before proceeding. For activation, include those same fields alongside the validated `version` and `review_token`. Comparison is optional and grants no approval.

### Review and activate

Inspect the following fields from `POST /ontology/management/changes/{id}/validate` before submitting the review token.

| Field | Review |
| --- | --- |
| `affected_applications` and `contract_migrations` | Check the application IDs, current Contract revisions and selections whose definition fingerprints will change. Named inputs, aliases and field assignments stay intact. |
| `identity_checks` | For selected objects, compare existing keys to the candidate. Any missing key blocks the transfer. New keys are allowed. The FDE verifies that the same identifiers still represent the same entities and that units retain their meaning. |
| `policy_migrations` | Review the previous policy revision, replacement pipeline and binding, interval or on-change mode, enabled state and source age limits. |
| `retained_runs` | When restoring a revision, verify which previous publications will return. |
| `issues` | Resolve every conflict and validate again. The API withholds the review token while issues remain. |

The service checks public object properties, keys, interfaces, link roles, endpoints, cardinality and named input requirements. It rejects a required input whose candidate delivery age cannot satisfy its declared limit. A dataset that becomes an object backing table cannot automatically replace a selected dataset. Breaking changes need a coordinated consumer migration.

The service carries source limits across table renames when the logical input and lookup assignments identify a unique replacement. An active policy needs refreshable managed sources. Changing pipelines pauses the previous schedule and transfers its cadence and next due time to the replacement. A conflicting destination policy blocks the change. The API supersedes pending slots for the previous policy revision and records policy decisions with the change.

Activation rechecks the reviewed versions and commits the publication pointers, model revision, Contract updates and schedule changes together. Each application request reads one consistent selection. A concurrent Contract edit, changed policy or replaced publication invalidates the review. Retry the same successful activation to recover a lost response.

To switch back, propose `restore_revision` against the current model and review the result. At each change the service records the publication in use for each explicit binding, including any refresh since activation. These records start when the upgraded API creates the `ontology_revision_publications` table. The selected outputs must still exist and pass compatibility checks. An older revision without recorded evidence requires new candidate runs. Restoring a mapping preserves current application requirements and policies. Future refreshes can advance the restored publication.

## Available operations

The pipeline stores a runtime-independent plan. Validation and finalization need no compute profile. The binding selects the deployment default when the request omits `runtime` and persists the selected name. Each run records its resolved configuration. Execution renders SQL through the selected adapter. Previously finalized `duckdb-v1` versions retain their original query and fingerprint for replay.

Managed versions support projections with optional distinct rows, conversion with optional string trimming, [explicit unit conversion](value-types.md#normalize-the-source), literal comparisons on string, integer and boolean columns, many-to-one joins and grouped totals. A projection can rename or copy a column with `source`. A join reads named inputs or earlier steps and must cover the right side's key, so it never multiplies rows. The default `kind` requires a match. `left` keeps unmatched rows with nulls. A group can count rows with `count` and add `aggregates`, which count the non-null values of a column or sum an integer column. An empty sum is zero. When a value depends on an optional input, the compiler demands `requires` with that input's name and returns null while it is absent. A missing source therefore never reads as zero. Plans with left joins, aggregates or renamed columns recompute in full on each refresh. Effective-dated lookups remain part of the source binding. Keep arbitrary SQL in the trusted installation. The OpenAPI [request schemas](../apps/api/openapi.json) describe all supported operations.

| Operation | Behavior |
| --- | --- |
| `POST /management/pipeline-drafts`, `GET /management/pipeline-drafts`, `GET` and `PUT /management/pipeline-drafts/{id}` | Create, discover, resume and replace a draft using its expected version. |
| `POST /management/pipeline-drafts/{id}/validate`, `/finalize` or `/discard` | Return inferred schema and diagnostics, freeze the reviewed definition as an immutable version, or close the draft. |
| `GET /management/pipelines/{pipeline}`, `POST /management/pipelines/{pipeline}/retire` | Inspect a version and dependents or retire it. Typed versions include `spec`, `lineage` and the columns, types and key of every step. Installed SQL returns `spec: null`. Use `GET /pipelines` for discovery. |
| `GET /runs/{id}/steps/{step}/rows` | Compute up to 25 rows of one step from the snapshots that run used. See [step previews](../README.md#inspect-a-step). |
| `POST /management/changes/{id}/runs` | Queue candidate validation for changed mappings and property Value Types and return run IDs. Keep polling and preview on existing run endpoints. |
| `POST /management/changes/{id}/compare` | [Compare object values](#compare-object-values) by business key and select examples to inspect. |
| `POST /management/changes`, validation and activation | Accept explicit mappings, compare affected bindings and consumers, and select validated results. Preserve metadata-only changes. |
| `POST /management/connections`, `POST /management/connections/{id}/resources` | Register a permitted profile or file connection and versioned resource. Use existing sync endpoints once a resource is registered. |

Use the existing FastAPI route, schema, model and service conventions. Publish structured request and response schemas in OpenAPI. Exercise the workflow with HTTP tests independent of a generated SDK. Require expected versions on mutable drafts and idempotency on queued work and activation. Return conflicts for stale review and structured diagnostics for invalid definitions. Keep the browser client read-only.

## Remaining validation and operational work

Automated tests cover PostgreSQL and CSV ingestion, activation rollback, competing refreshes, Contract changes, deleted Iceberg outputs, foreign keys, distinct pairs, replay and standalone counts. Live SQL Server verification, live cross-engine verification for managed operations, production-scale load tests and automatic cleanup of abandoned outputs remain open.

## Release checks

- Run a clean-spoke HTTP test against PostgreSQL and Iceberg plus an upgrade test with existing registry pipelines, Contracts, pending work and historical publications. Verify API and worker restarts at each handoff.
- Exercise the existing [refresh workflow](refresh-planning.md) with a second upload, a failed refresh and a source remap that preserves column names. A source remap must trigger impact review even when the field schema is identical.
- Test exact snapshot replay, expired inputs, compiler drift, conflicting retries, rollback and orphan candidate cleanup. Retain everything referenced by a live selection, in-flight job or retained historical run.
- Keep the initial service in a trusted environment. Before exposing new management writes across trust boundaries, enforce caller identity, source permissions, resource quotas and audit attribution.
