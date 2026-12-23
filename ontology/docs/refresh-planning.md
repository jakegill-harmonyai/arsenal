# Plan and run pipeline refreshes

Use `POST /ontology/refresh-policies/preview` from an FDE's editor to inspect the current installation. The preview reads one consistent PostgreSQL snapshot. It never contacts a source system, scans Iceberg, changes a binding, saves a policy or queues a run. It uses the binding behind each current publication. A new draft or saved candidate leaves that selection alone.

## Trace a change

Submit `{}` to compare the published inputs with the latest committed sync checkpoints. To simulate a new delivery, pass one or more registered table names in `changed_tables`. The example below uses the [connected factory](../deploy/README.md#connected-factory-on-local-dev) after upgrading the API. Set `api` to your installation's Ontology URL.

```sh
api=http://127.0.0.1:5391/products/ontology/api/ontology
curl -fsS "$api/refresh-policies/preview" -H 'Content-Type: application/json' \
  -d '{"changed_tables":["raw.factory_results"]}' |
  jq '.[] | select(.affected_by | length > 0) | {pipeline, state, waiting_for}'
```

With the factory up to date, the correction has three effects.

| Pipeline | Decision | Reason |
| --- | --- | --- |
| `failures_by_site@1` | `ready` | Reuse inspections, the effective-dated cells lookup and work orders. |
| `gauges@1` | `ready` | Derive gauges from the corrected readings. |
| `lot_gauges@1` | `waiting` | Wait for Gauge to publish from the same readings. Keep the existing Production Lot publication. |

The response includes all selected pipelines in dependency order. `affected_by` tracks hypothetical changes along every path, including a lot change that reaches the link through Production Lot. It is empty when no changes were simulated. `changed_tables` on each decision lists direct differences or simulated changes. `changed_parents` records upstream publications whose output snapshots differ from the saved pins. Compare `parents` and `published_run_id` with the run history for details.

A `current` decision means that the binding, runtime and inputs match the published result. A `running` decision includes the ID of a queued or executing refresh. A `waiting` decision lists the upstream outputs that need to finish. A `blocked` decision names the unavailable dependency or failed selection. Static sources are manual only. Simulation preserves actual blockers such as an uninstalled sync or failed ingestion. A stopped refresh can become eligible again when new input arrives. The preview cannot guarantee that a retained snapshot still exists or that the underlying data passes validation.

## Review a binding change

Supply an explicit selection for each pipeline you want to change. For example, to test binding 42 against a report currently published from binding 15, send the following body. Substitute IDs from your installation.

```json
{
  "bindings": {
    "failures_by_site@1": {
      "binding_id": 42,
      "expected_published_binding_id": 15
    }
  },
  "changed_tables": ["raw.factory_work_orders"]
}
```

If the candidate omits optional orders, that table no longer affects the report. The binding change itself still requires a refresh. Run a successful validation of the candidate to clear `unverified_binding`. Use `null` for the expected binding when there is no publication yet. Include selections for any unpublished endpoints needed by a link.

Unknown bindings return 404. An unknown source or wrong pipeline selection returns 422. Stale selections, missing endpoint bindings, cycles and incompatible installed definitions return 409. A preview is advisory. It starts from published bindings even if an FDE has since selected a different binding in a policy. Use the policy list to check that selection.

## Select a binding

**Automatic execution requires an enabled policy and a worker configured for its mode.** Both modes default to off. A pipeline without a policy stays manual. Source sync schedules continue to work independently.

1. Save an immutable binding and complete a successful validation or refresh. A schema check or replay alone is insufficient. Every bound source, including lookups, needs an installed sync with a committed checkpoint. Static Iceberg sources remain available for manual pipelines.
2. For a join-table pipeline, enable both endpoint policies first. In the factory, select Production Lot and Gauge before selecting the link. A reference stored in an object property adds no execution dependency.
3. Call the API from the FDE's development environment. The generated browser client exposes only policy reads. API authorization is still deferred, so use a trusted development environment. Substitute a verified binding ID for 42.

```sh
curl -fsS -X PUT "$api/refresh-policies/failures_by_site@1" \
  -H 'Content-Type: application/json' \
  -d '{"expected_revision":0,"binding_id":42,"enabled":true,"mode":"on_change"}'
```

Use zero for first activation. Subsequent PUTs replace the complete settings and require the revision just read. A competing edit returns 409. Read the new selection and review it before retrying. An identical request with the current revision leaves the history unchanged. Saving another binding or validating a replacement never changes ownership. To roll back, explicitly select the earlier binding in a new revision.

| Setting | Meaning |
| --- | --- |
| `mode: "on_change"` | Automatically submit a refresh when the selected binding, resolved runtime, committed inputs or required publications differ from the current result. Omit `interval_seconds`. |
| `mode: "interval"` | Evaluate committed inputs at fixed UTC intervals. Include `interval_seconds` of at least 60. The first UTC slot is one interval after activation. Resume, a binding replacement or a cadence change starts a new interval. Changing only age limits preserves the slot. |
| `max_input_age_seconds` | Optional positive limits keyed by bound table, for example `{"raw.factory_results":3600}`. Age starts at the last successful sync. It describes delivery age. It cannot establish the age of the underlying business event. |
| `enabled: false` | Pause an existing selection. Repeat its binding, mode, interval and age limits. A pause clears the next slot, lets active work finish and blocks dependent links. Resume with `enabled: true` and the latest revision. |

A policy protects the selected binding immediately, including while paused. `POST /ontology/runs` permits one outstanding refresh of that binding. Resubmitting the same request ID returns the same run. A manual refresh can recompute current data or explicitly retry a stopped selection. It must still pass source freshness checks and wait for enabled, up-to-date endpoint producers. Validation and replay remain independent. Wait for outstanding refreshes before activating or changing the binding.

## Enable automatic execution

1. Drain and stop older workers before enabling this release. An older worker can claim a delayed retry early. Upgrade the API first. Its [additive migration](../migrations/005_interval_retries.sql) preserves existing publications, selections, queued runs and history. The worker checks for the scheduling and retry columns at startup.
2. Review `GET /ontology/refresh-policies` before enabling a mode. Workers will evaluate previously saved policies, including those created while scheduling was disabled. Pause selections that should stay idle.
3. Set the desired flags on the worker. For Shipyard, merge them into the worker's `values.env` alongside the existing registry and connection settings. For Compose, export them before starting the worker with the same project and Compose files as the API. FDEs control individual policies through the API.

| Worker setting | Behavior |
| --- | --- |
| `ONTOLOGY_REFRESH_ON_CHANGE=1` | Recheck enabled on-change selections every five seconds. |
| `ONTOLOGY_REFRESH_INTERVAL=1` | Check enabled interval selections when their UTC slot is due. |

Enable either mode or both. A pipeline can wait on an endpoint that uses the other mode. If that endpoint needs refreshing, a worker must support its schedule or an FDE must refresh it manually.

A separate worker thread polls every second and processes up to 32 due policies per pass. Queue depth and execution time affect latency. The planner reads the PostgreSQL ledger. It never polls the ERP or opens Iceberg under a lock.

Each pass reads a repeatable snapshot of the selected bindings, checkpoints, active jobs and upstream publications. Concurrent workers skip claimed outputs and still read all required endpoint policies. The planner inserts a normal refresh with pinned inputs, saves its decision and advances the next check in the same transaction. The run worker verifies the snapshots and schema, computes the result and publishes only after validation.

A busy output keeps its original pins. A later pass combines additional deliveries into one follow-up using the latest committed inputs. A failed or cancelled refresh stays stopped for the same selection until an FDE retries it or its inputs or binding change. A pending upload preserves the last completed sync outcome. Validation and replay never publish. A paused or outdated endpoint blocks downstream work even if the previous result is still readable.

To stop future submissions, pause individual policies or remove the relevant flag from every worker and restart them. Already queued or executing runs keep their pins and can finish. Source ingestion and manual execution continue.

## Fixed intervals

To check the site report every 15 minutes, use the verified binding and current policy revision from your installation. The example creates the first revision.

```sh
curl -fsS -X PUT "$api/refresh-policies/failures_by_site@1" \
  -H 'Content-Type: application/json' \
  -d '{"expected_revision":0,"binding_id":42,"enabled":true,"mode":"interval","interval_seconds":900}'
```

A policy activated at 09:00 UTC is first due at 09:15. If the worker is offline for three slots and returns at 09:52, it evaluates 09:45 once using the latest committed inputs. Unchanged inputs produce a skipped decision. Changed inputs produce one refresh. Both paths advance `next_due` to 10:00. The original activation time determines the cadence.

A busy pipeline or unavailable dependency keeps one slot pending. Workers recheck it every five seconds. A link waiting since 09:15 that becomes ready at 09:52 uses the original 09:15 decision, submits once and advances to 10:00. The ledger enforces one decision per catalog, versioned pipeline, policy revision and scheduled time. Pausing or replacing the policy supersedes its pending decision.

## Retry and restart behavior

The mapping queue allows three total attempts per run, including replacements after lease expiry. A local storage timeout, connection reset, aborted connection or Iceberg service outage can requeue the same request after five seconds on the first failure and ten seconds on the second. `retry_at` is the earliest eligible claim time. The worker releases its claim during the delay so other work can proceed. Each attempt uses a new private output table and the original binding, runtime and input snapshots.

A restart retains queued work, pending slots and retry times in PostgreSQL. Late workers cannot publish after cancellation or lease loss. A cancellation during backoff clears the timer. A missing snapshot, invalid schema, permission error or failed data check ends the run immediately. Explicitly retry a stopped selection by submitting a new refresh request ID once the problem is resolved. To reproduce the original inputs without publishing, use replay.

An ambiguous Spark timeout or expired Spark lease stops the run. The adapter does not persist a remote job ID yet. Check the remote job before resubmitting. Source syncs retain their separate recovery protocol. An upload whose Iceberg commit survived a worker interruption can recover the existing snapshot from its receipt.

## Inspect selection history

```sh
curl -fsS "$api/refresh-policies" | jq '.[] | {pipeline, revision, enabled, next_due, decision}'
curl -fsS "$api/refresh-decisions?pipeline=failures_by_site@1&limit=10" | jq '.items'
```

The policy list evaluates configured outputs in dependency order, including paused ones. `decision` reports the current publication, active refresh, input changes, upstream dependencies and blockers. `inputs` includes committed raw and endpoint pins, with snapshot IDs encoded as decimal strings. A paused endpoint, missing registration, failed sync or expired input can leave the previous successful result readable while blocking new work. A pending upload cannot reset input age.

A pending slot updates in place as dependencies change. A finalized decision retains its settings, assessment and input pins. For submitted work, `run_status` and `retry_at` reflect the linked run at read time. Page newest first with `next_cursor` and the same pipeline filter. Reads, previews, rejected edits and unchanged polls add no records.

| Cause | How to interpret the decision |
| --- | --- |
| `activated`, `updated`, `paused`, `resumed` | The FDE changed the selection. Review `policy.revision` and the saved settings. |
| `on_change` | The planner queued a ready selection. Use the top-level `run_id` with `GET /ontology/runs/{id}` for its status, attempts, output or error. |
| `interval` | `scheduled_for` identifies the UTC slot. `slot_status` is `pending`, `skipped`, `submitted`, `stopped` or `superseded`. A submitted decision links to its run even after failure or cancellation. |
| `readiness` | A worker observed a change without submitting a job. Inspect `policy.decision` for blockers, pending parents and the publication being served. |

### Inspect a refresh in the workspace

Open [Pipelines](http://127.0.0.1:5391/ontology/pipelines?pipeline=lot_gauges%401) and select **Run history**. The served run stays available while a dependency is waiting or a later attempt fails. Select the producer to inspect its lineage. Select a raw destination to see the resource and delivery history. **Refresh decisions** shows the recorded assessment at each change and the current status of its linked run. A successful publication can move ahead of an older assessment.

On the output node, **Current** compares published inputs with the committed checkpoints and required publications. The source inspector measures elapsed time from successful delivery and the time it took to publish the pinned snapshot. Neither measurement establishes when an event happened at the source. **Status unavailable** indicates a read failure. Only a successful inventory read can identify manual operation.

Analytics reads the published catalog and pins the selected run for the lifetime of the report. An open report can keep the previous result until reopened. Scheduling settings, failed candidates and raw checkpoints stay in Ontology. From the platform root run `node tests/integration/verify-refresh.mjs` against the connected factory with active policies and the sample dashboard installed. This check reads the deployed report and injects a waiting link and a failed run into its browser session only. The Pipelines check accepts GET requests only. The dashboard check permits the existing read-only visual queries and intercepts the Analytics viewer’s separate thumbnail request before it can queue a write.

### Factory verification

The [worker tests](../tests/api/test_reconciliation.py) correct reading `R-00001` with all six factory policies enabled. Failures by site and Gauge refresh independently. The lot–gauge link waits for the new Gauge publication and uses the same readings snapshot. Cleveland changes from 42 to 43 failed inspections and 46 to 47 failed checks. The count with open work remains 38. Both link publications contain 720 pairs. The other three publication IDs stay unchanged. A query pinned to the original report still returns the earlier counts.

The [interval tests](../tests/api/test_intervals.py) exercise two competing planners, skipped slots, restart after enqueue, and recovery after a candidate write. The [link tests](../tests/api/test_links.py) cover a link that waits through multiple slots for Gauge. The [queue tests](../tests/api/test_queue.py) cover cancellation, retries, lease loss and late completions.

### Local release verification

Shipyard deployed 0.3.14 to the connected factory in two revisions. Revision 55 upgraded the three Ontology workloads with scheduling disabled. Revision 56 enabled both worker modes. All four persistent volume bindings remained unchanged.

A backend upload corrected synthetic reading `R-00001`. The site report published as run 20, Gauge as run 21 and the link as run 22. The link pinned Gauge 21 and the earlier Production Lot run 13. All five dashboard visuals read run 20. Cleveland showed 43 failed inspections and 47 failed checks. A query pinned to run 15 retained 42 and 46. Restoring the original CSV produced runs 23, 24 and 25 respectively. The three unaffected outputs retained their original runs throughout. These identifiers describe this installation only.
