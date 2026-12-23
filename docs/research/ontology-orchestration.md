# Batch pipeline orchestration

**Proposed next sprint for Ontology.** Once a corrected inspection export has been processed, the next Analytics query should see it without an FDE submitting each dependent run. Keep the existing PostgreSQL ledger and Python worker in the spoke. Add a planner that compares the inputs each output should use with the inputs its current publication actually used.

A **sync** decides when to copy an external resource to raw Iceberg. A **refresh policy** selects an approved binding and decides when to recompute its output. A **run** computes and validates that result against fixed snapshots. A **publication** makes a successful refresh available to readers. Several pipelines can share one SQL sync and refresh on different schedules.

This plan extends the [connector model](ontology-connectors.md) and the [service plan](../../modules/ontology/PLAN.md). All policy changes, deliveries and manual runs go through the backend. FDEs can call the API from their editor today for [existing operations](../../modules/ontology/docs/connectors.md). The policy endpoints below are proposed. Pipelines and Ontology remain read-only.

## Follow one corrected CSV

An FDE submits a complete replacement for `inspection-results.csv` using the existing upload API. The worker verifies the Iceberg commit and advances the PostgreSQL checkpoint for `raw.factory_results`. This is the first point at which the correction can affect a report.

```mermaid
flowchart LR
    F["Inspection results CSV"] --> R["Raw results checkpoint"]
    R --> D["Failures by site"]
    R --> G["Gauge"]
    R --> L["Inspected with"]
    G --> L
    P["Current Production Lot"] --> L
    I["Current raw inspections"] --> L
    I --> D
    C["Current cells and work orders"] --> D
    D -.->|Next unpinned query| A["Analytics"]
```

1. **Failures by site** can run immediately using the new results and existing inspections, cells and orders. **Gauge** can run independently. The current single worker can execute these in either order.
2. **Inspected with** also consumes the CSV. It waits for Gauge to publish from the same results snapshot, then pins that publication and the existing Production Lot publication. Both paths from the CSV lead to one link refresh.
3. If Gauge fails, the new site report can still publish. Keep the previous Gauge and link results visible, record the failure and explain which dependency blocks the link. Do not join the corrected readings to obsolete gauges.
4. [Analytics](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/catalog/ontology.py) resolves the catalog on a new request. A new unpinned query sees the new report. A pinned request stays on its chosen run. Live updates to an open browser tab are a separate feature.

### Impact verified against local-dev

A read-only check on 20 December 2026 traced the six published bindings, their run inputs and the seven registered syncs. The table predicts the work **after opt-in**, assuming only the named checkpoint changes. The [local deployment](../../deploy/ontology.md#connected-factory-on-local-dev) uses `raw.factory_*`. The [example mappings](../../modules/ontology/apps/api/examples/erp) also support installations with the original `raw.erp_*` tables. Derive the graph from the installed binding IDs.

| Changed raw input | Direct consumers | Additional work or ordering |
| --- | --- | --- |
| Inspection results | Failures by site, Gauge, Inspected with | Wait for Gauge before publishing the link. |
| Inspections | Inspection, Failures by site, Inspected with | Reuse the current lot and gauge endpoints. |
| Lots | Production Lot, Inspection | Refresh Inspected with after Production Lot publishes. |
| Cells | Failures by site | The effective-dated lookup is a dependency. |
| Work orders | Failures by site | Only when the optional orders input is bound. |
| Production orders | Production plan | No other consumer. |
| Shifts | None | A workbook delivery can succeed without triggering a mapping. |

A new snapshot can produce identical rows. V1 recomputes each affected output in full once per selected set of inputs. Row-level change detection can come later.

## How other platforms make scheduling decisions

| Decision | Primary reference | Proposed behavior in Ontology |
| --- | --- | --- |
| What starts work? | Foundry distinguishes a committed dataset update from a successful job that wrote nothing. Its [trigger reference](https://www.palantir.com/docs/foundry/building-pipelines/triggers-reference) treats these as separate events. | React when the raw checkpoint or current publication advances. Upload receipt, validation and replay leave downstream work unchanged. |
| Which outputs should run? | Foundry [separates triggers from build scope](https://www.palantir.com/docs/foundry/building-pipelines/create-schedule) and [recommends a single schedule owner per dataset](https://www.palantir.com/docs/foundry/building-pipelines/scheduling-best-practices), with external syncs scheduled separately. | Give each output one active policy. Follow the affected dependencies and skip targets already published from the same binding and input snapshots. |
| Must every input change? | [Airflow asset scheduling](https://airflow.apache.org/docs/apache-airflow/stable/authoring-and-scheduling/asset-scheduling.html) supports any or all inputs changing. Its all-input rule combines repeated updates while waiting. [Dagster eager automation](https://dagster.io/docs/guides/automate/declarative-automation) responds to any changed dependency and waits for missing or running parents. | A new quality CSV can reuse unchanged ERP inputs. If gauges are being rebuilt from that CSV, wait for their publication before computing lot and gauge pairs. |
| How far does a failure spread? | Foundry [retries eligible jobs within a build](https://www.palantir.com/docs/foundry/building-pipelines/create-schedule) and [stops dependent work by default](https://www.palantir.com/docs/foundry/data-integration/builds). Completed outputs can survive a failed build. | Retry transient failures against the same inputs. Block affected descendants, let independent branches publish and preserve the last successful result per output. |
| When does automation start? | [C3 AI’s execution guide](https://docs.c3.ai/docs/platform/8.12/topic/di-pipeline-execution-types) distinguishes configuration from activation and recommends a manual test first. | Explicitly activate a verified binding through the backend. Saving a candidate leaves the running policy alone. |
| How should bursts behave? | [Databricks table triggers](https://docs.databricks.com/gcp/en/jobs/trigger-table-update) distinguish waiting after the last update from enforcing a minimum gap between runs. | Start with one active refresh and one pending evaluation per output. Offer a fixed interval for expensive outputs. |
| Is the data fresh? | [Foundry health checks](https://www.palantir.com/docs/foundry/maintaining-pipelines/recommended-health-checks) distinguish sync freshness, time since update and freshness of the data itself. | Report input age, publication age and latest attempt separately. Only report business data freshness when a trustworthy source timestamp exists. |

## Design for the spoke

### Use the existing ledger

The [ingestion worker](../../modules/ontology/apps/api/src/services/ontology/ingestion/worker.py) already schedules SQL reads, recovers interrupted Iceberg commits and records successful sync checkpoints. The [run service](../../modules/ontology/apps/api/src/services/ontology/run/service.py) saves immutable inputs. [Worker claims](../../modules/ontology/apps/api/src/services/ontology/run/attempt.py) already have leases and attempt limits. The [publication service](../../modules/ontology/apps/api/src/services/ontology/publication/service.py) selects the highest successful refresh ID for each pipeline. These records contain the evidence needed to recover after an outage.

Use a periodic [reconciliation loop](https://kubernetes.io/docs/concepts/architecture/controller/) in the existing [worker](../../modules/ontology/apps/api/src/worker.py). Treat a committed change as a trigger even if the worker discovers it by polling. Compare durable state after startup and on every pass. An outage covering three replacement files requires a catch-up to the latest valid inputs. Keep all delivery receipts for audit. Processing every intermediate revision belongs to a different delivery contract.

A second scheduler would have to coordinate its job state with the ledger that already decides what readers see. The initial deployment adds no broker, external scheduler or hub endpoint. Shipyard deploys the software and checks workload health. The spoke owns every decision, snapshot and run. Keep planning separate from DuckDB and Spark execution so a future orchestrator can submit the same pinned runs. Revisit a separate scheduler when measured planning lag, partition backfills or coordination across services require one.

### Derive execution dependencies

1. Select one immutable binding for each automated `(catalog, pipeline@version)`. The FDE opts in after a successful validation or refresh of that binding. Verify the installed definition, runtime and source registrations. Saving a draft, adding a binding or deploying an image never opts it in.
2. Derive raw edges from [`tables(binding)`](../../modules/ontology/apps/api/src/ontology/iceberg.py), which includes lookups. An omitted optional input adds no edge. A configured input remains required. Initially automate managed sync destinations only. Static Iceberg tables remain available for manual runs and replay until they have an explicit change signal.
3. Derive publication edges from [`link_endpoints`](../../modules/ontology/apps/api/src/lib/installation.py). Require both endpoint policies before automating a link and reject cycles with the offending path. The [Inspection → Production Lot reference](../../modules/ontology/docs/links.md) is navigable, but its mapping reads raw lots. Traversing every ontology relationship as an execution edge would create false dependencies and cycles.
4. Use the same derived edges in scheduling and lineage. Keep source bindings and the trusted registry authoritative. General transformations consuming arbitrary published datasets are a later extension of the publication edge.

### Decide when to refresh

| Mode | Eligibility |
| --- | --- |
| Manual | Default for existing installations. An FDE submits a refresh explicitly. |
| On change | Reevaluate after any bound checkpoint, endpoint publication or selected binding changes. All required inputs must be ready. Unchanged inputs can be reused. |
| Fixed interval | Evaluate changed inputs on UTC slots anchored at activation. Persist the next due time. Collapse missed slots to the latest overdue evaluation and skip unchanged inputs. Preserve a pending slot if upstream work is unfinished. |

SQL sync intervals and file arrivals still govern acquisition. A mapping interval never polls a customer database. A timer alone never creates a newer publication from unchanged inputs. An explicit manual refresh can recompute the selected binding. Cron calendars, coordinated source exports and historical backfills are deferred.

For every due target, evaluate its ancestors first against one consistent ledger snapshot.

1. Collect the selected binding ID, resolved runtime configuration, each raw table UUID and snapshot ID, and each endpoint publication's run ID and output snapshot. Use a stable ordering for equality. [Iceberg snapshot IDs identify snapshots](https://iceberg.apache.org/spec/), so compare for equality and use the ledger to select the current version. Never take the highest snapshot ID or substitute a newer Iceberg head.
2. Block on a missing checkpoint, changed registration, failed latest required sync, expired required freshness budget or unavailable endpoint. A failed sync never advances its checkpoint. A previously published output stays readable. Recheck blocked work when the condition changes.
3. An upstream pipeline may still serve its last good result while a replacement is pending or failed. Check that each upstream publication matches its selected binding and required inputs, even before its new run has been queued. A paused or missing endpoint policy blocks automatic link refreshes. Where paths share a raw input, both must use the same snapshot. A link waits for a slower upstream schedule when its endpoint needs refreshing. Independent ERP tables can have different extraction times. This gives no guarantee of a single source transaction across tables.
4. Compare the desired inputs with the current publication. Skip a match. Queue a ready mismatch once. While a refresh is queued or running, leave its pins unchanged. Remember that another evaluation is due. After completion recompute from the latest checkpoints and issue at most one follow-up for the accumulated changes.
5. Publish per pipeline using the existing validated refresh rules. A completed run can become visible while a newer input waits. If a parent advances again, reevaluate descendants. Keep validation, replay, cancellation and failed runs out of current reads. An explicitly cancelled or terminally failed selection stays stopped until its inputs or binding change, or an FDE explicitly retries it.

**Consistency limit.** A new endpoint may become current before its links. Existing [link reads](../../modules/ontology/docs/links.md#publish-and-read) can return a conflict if a target disappears. Show the affected link as waiting or failed and preserve the historical pins. Do not promise atomic visibility across pipelines. A future coordinated release would need a separate publication contract.

### Persist decisions and protect concurrent work

| Proposed record | Responsibility |
| --- | --- |
| Refresh policy | One current selection per catalog and versioned output. Keep its revision, enabled state, binding, mode, interval, optional input age limits and next due slot. Preserve previous revisions for audit. |
| Refresh decision | Record the policy revision, cause, scheduled slot if any, selected inputs, outcome, blocking dependency or failure, and resulting run ID. Record transitions and due slots, avoiding a new row for each unchanged poll. |
| Existing run and sync records | Keep owning attempts, request IDs, leases, input and output snapshots, validation results and checkpoints. Link the decision to the run without changing its publication eligibility. |

- **Plan in bounded batches.** Run a short periodic pass with its own database session, independent of long computations. Index enabled policies by next check and catalog. Claim due policies with [PostgreSQL row locks and `SKIP LOCKED`](https://www.postgresql.org/docs/18/sql-select.html). Use that option only to distribute work. Read the complete dependency set, including parents another planner has locked.
- **Make submission atomic.** Use [repeatable read](https://www.postgresql.org/docs/18/transaction-iso.html) for one planning decision. Load managed checkpoints and [publication pins](../../modules/ontology/apps/api/src/services/ontology/publication/pins.py) in the same transaction. The current [inventory helper](../../modules/ontology/apps/api/src/services/ontology/ingestion/inventory.py) opens its own session. Add a session-aware query and share the internal run insertion path with manual submission. Persist the decision, request ID, frozen inputs, run and next check together. Retry serialization conflicts from a fresh read.
- **Protect one writer.** Serialize activation and both refresh submission paths on the same output key, including first activation. Apply the same dependency checks to manual refreshes of managed outputs. Reject conflicting binding changes and overlapping refreshes while managed. Enforce one timed decision per policy, revision and UTC slot. Continue a pending decision when its inputs become ready. Each submission gets a durable request ID that uses the [existing uniqueness constraint](../../modules/ontology/apps/api/src/models/ontology/model.py) for retries. Keep the existing behavior for unmanaged pipelines. Rollback to an earlier binding is a new explicit selection.
- **Validate outside the transaction.** Keep Iceberg reads, schema projection and compute outside database locks. Check the selected snapshots in the worker before executing, including [snapshot availability](https://iceberg.apache.org/docs/latest/maintenance/). Missing snapshots fail visibly. Never resample during a retry.
- **Bound retries.** Extend lease recovery with delayed retries for known transient failures such as a temporary storage timeout. Start with three total attempts per run, sharing one budget with lease recovery. Preserve the request and pins, renew the claim and isolate each attempt's candidate output. Reject late results. Invalid schema, keys, missing references, permission failures and cancellation stop immediately. Persist the next retry time. Reconcile ambiguous remote execution before retrying.

## FDE workflow and visibility

Keep the service's [FastAPI conventions](../../modules/ontology/PLAN.md#3-api-run-lifecycle-and-recovery). The new routes below are relative to `/ontology`. Use the existing draft and validation workflow before enabling automation. The operator still installs trusted definitions and credentials. FDEs choose installed resources by ID. The future authoring SDK and MCP tools should call this API.

| Proposed operation | Behavior |
| --- | --- |
| `POST /refresh-policies/preview` | Accept a proposed selection and report dependencies, the currently published run, planned work and blockers. Save nothing. |
| `PUT /refresh-policies/{pipeline}` | Activate, pause or replace a policy with an expected revision. Reject a stale revision with 409. A pause stops new automatic submissions and lets active work finish. Resume reevaluates current inputs. |
| `GET /refresh-policies` | Return mode, selected binding, revision, dependencies, next evaluation and readiness for each output in one response. |
| `GET /refresh-decisions?pipeline=…` | Page through decisions with causes, input changes, blocked parent, run ID and retry timing. Link to existing run and sync details. |

For example, after validating binding 42 for `failures_by_site@1`, an FDE could send this first policy to `PUT /ontology/refresh-policies/failures_by_site@1`. Use the actual binding ID from that installation. Fixed intervals also take `interval_seconds`. Optional `max_input_age_seconds` values are keyed by bound raw table.

```json
{
  "expected_revision": 0,
  "binding_id": 42,
  "enabled": true,
  "mode": "on_change"
}
```

Expose status in existing **Pipelines** node details and **Run history**. Show what changed, what is waiting and the last successful publication separately. For example, “Waiting for Gauge to finish processing inspection-results.csv. Serving the previous link publication.” Keep preview tables unchanged. No upload, scheduling, retry or editing controls belong in the browser.

Measure source delivery age from the last successful sync, publication age from the successful refresh and propagation delay from checkpoint to publication. A configured age limit blocks new runs that would use an expired input and flags the served result as stale. With no source timestamp, business freshness is unknown. Track pending age, blocked duration, retries and failures by reason. Use these measurements to choose polling frequency and capacity.

## Delivery order

| Step | Work | Exit test |
| --- | --- | --- |
| 1. Explain impact | Build a pure dependency and readiness planner using current bindings, lookups, checkpoints and endpoint pins. Run it against the factory without enqueuing jobs. | Reproduce the seven impact cases above. Reject cycles, missing parents and unexpected binding changes. |
| 2. Persist opt-in policies | Extend the ledger with policy revisions and decision history. Check the worker schema, test the API and regenerate OpenAPI. Keep automation disabled during upgrade. | A populated installation keeps every publication and starts no automatic mappings. A candidate binding cannot silently take ownership. Competing edits return a conflict. |
| 3. Refresh on change | Integrate the planner into the worker. Reuse the existing queue and validated publication path. Add endpoint readiness and one outstanding refresh per managed output. | A single new CSV checkpoint produces exactly three successful refreshes. The link runs once after Gauge. The three unrelated publication IDs stay unchanged. |
| 4. Handle time and failures | Add interval evaluation, retry timing, cancellation and restart recovery. Extend [queue](../../modules/ontology/apps/api/tests/api/test_queue.py), [ingestion](../../modules/ontology/apps/api/tests/api/test_ingestion.py) and [link](../../modules/ontology/apps/api/tests/api/test_links.py) tests using a controlled clock, real PostgreSQL and Iceberg. | Pass the failure drills below with two workers. Replaying an earlier run reproduces the original rows and schedules zero downstream runs. |
| 5. Verify the user workflow | Expose the read-only status, test Analytics and deploy matching API, worker and web releases through Shipyard. Activate policies on the local demo through the API, starting with endpoint producers. | The shell explains a pending link and a failed run. A new report query reads corrected values. A browser network test finds no mutations. |

### Release drills

The two data checks below passed with the [standalone runner](../../modules/ontology/apps/api/src/ontology/runner.py) and a disposable copy of the [factory seed](../../modules/ontology/apps/api/examples/erp/seed.py). These checks establish expected rows and failure behavior. Automated submission, link ordering and concurrency still require API and worker integration tests.

- **Business correction.** Change reading `R-00001` on inspection `QC-00001` to exceed its tolerance and set `in_spec` to false. Preserve every reading ID, lot and gauge. Cleveland moves from 42 to 43 failed inspections and from 46 to 47 failed checks. Its count with open work stays at 38. Dayton and Toledo remain unchanged. The baseline [720 distinct pairs](../../modules/ontology/docs/links.md#the-factory-example) remain identical. A query pinned to the original run returns its previous counts.
- **Failure isolation.** Change the instrument description for one reading of `G-MCH-C01-1`, leaving other readings of the same gauge unchanged. The [gauge definition](../../modules/ontology/apps/api/examples/gauges.yaml) produces a duplicate key. Fail Gauge, block the link and allow the independent site report to succeed. A corrected file unblocks both. An invalid file rejected during ingestion changes no checkpoint.
- **Recovery and duplicate work.** Retry the upload with the same request ID, interrupt execution between Iceberg and ledger commits, race planners and restart after queue insertion. Prove one effective refresh for the selection. Deliver two further snapshots during a long run and verify one follow-up at the latest inputs. Miss three timer slots during shutdown and verify one catch-up.
- **Safe rollout.** Run the planner in preview mode before opt-in. Keep scheduling disabled until every worker understands policies and retry timing. Pause automation and drain or cancel active work before reverting worker versions. Keep the last successful publications, policies, sync history and raw snapshots. Restore a previous binding through a new policy revision.

Defer incremental computation, streaming, generic pipeline authoring, executable code uploads, remote edge collectors and application write-back. Keep this rollout inside trusted development environments until authentication and authorization cover the backend operations.
