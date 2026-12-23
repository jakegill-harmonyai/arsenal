# Diagnose application readiness

An ERP sync failed overnight. Can the production team still use yesterday's quality report? Is lot selection affected too? Ask the management API for a single view of the installation.

```sh
curl -fsS http://127.0.0.1:8010/ontology/management/readiness > readiness.json
jq '.applications[] | {application_id, capabilities: [.capabilities[] | {capability, state, usable}]}' readiness.json
jq '.pipelines["failures_by_site@1"]' readiness.json
```

The response uses one read-only PostgreSQL snapshot, one `checked_at` time and the active `ontology_revision`. It covers the whole installation, including saved application Contracts. Keep this endpoint on the trusted management network. It reads recorded evidence without contacting customer systems, querying Iceberg or starting compute. A storage outage or a deleted file can still prevent a read.

## Read the result

| State | Usable | Meaning |
| --- | --- | --- |
| `ready` | Yes | Required selections are present and the recorded evidence satisfies the configured limits. |
| `degraded` | Yes | The publication still qualifies. A delivery or refresh needs attention, new data awaits publication, or an optional input is absent or unusable. |
| `stale` | No | A delivery or its business coverage exceeds a limit, or the publication pins an earlier endpoint. |
| `unavailable` | No | A required publication or compatible binding is missing, or the service cannot verify a required age. |

`usable` is an assessment. Existing product reads and the compatibility check at `GET /applications/{application_id}/ontology/inputs` retain their behavior. The report neither revokes access nor changes a publication.

1. Find the application and capability in `applications`. Check each input's `status` and `issues` for compatibility. A bound input can still be stale. A missing optional input degrades only that capability. A required link also needs usable endpoints.
2. Follow the input's `pipelines` to the matching entries in the top-level `pipelines` map. The top-level `resources` list connects datasets, objects and links to all their producers. Each application lists its provided resources, including Contracts without named inputs.
3. Compare `publication` with `latest_refresh`. The publication identifies the selected result, its completion time and its exact run, binding and snapshot. A newer failed refresh leaves the previous publication in place. A reviewed validation can become the publication without a refresh. Replays never replace either result.
4. Inspect `sources` for the actual deliveries, including lookups. `delivered_at` and `age_seconds` describe the snapshot the publication used. `last_success_at` and `checkpoint` describe the latest successful sync. A pending upload cannot clear an earlier failure. Snapshot IDs are decimal strings.
5. Use `policy_decision` to see whether the scheduler can refresh the pipeline. A decision of `ready` means work can run. The served result can still be stale. Manual pipelines have a null decision.

## Set freshness limits

A refresh policy's [max_input_age_seconds](refresh-planning.md) limits delivery age by raw table. The report applies those limits to the served pins when the policy selects the published binding. A replacement policy describes future work until its binding publishes.

An application can require a tighter bound on any named input. For example, the following input in a capability's `inputs` list requires every contributing delivery to be at most one hour old.

```json
{
  "name": "sites",
  "kind": "dataset",
  "key": ["site"],
  "fields": {"site": {"type": "string"}},
  "max_source_age_seconds": 3600
}
```

Save the requirements and bindings through the [Contract API](../README.md#named-application-inputs). Changing an existing requirement needs a new capability version. Omitting this limit keeps the pipeline assessment. Each application can specify its own limit for the same resource. The report lists `expired_sources` and `unknown_sources` for the tightest applicable delivery limit.

Age starts when a sync succeeds. It measures delivery time. Business events in a newly delivered file can be older. Static Iceberg inputs have no sync timestamp, so their age is unknown. Recomputing a report from the same pins preserves their ages.

## Check business coverage

[Source definitions](source-semantics.md) give each published source its owner, timestamp roles and optional limits. Compare `freshness` with `coverage_freshness`. The second uses `complete_through` and `coverage_age_seconds` on the exact snapshot and definition version captured by the run. A re-created table with the same name sets `table_replaced` and requires a new definition.

The input's optional `max_coverage_age_seconds` applies independently of `max_source_age_seconds`. Check `expired_coverage` and `unknown_coverage` for tables that fail the tighter of the source and application limits. A missing required cutoff makes that input unavailable. An expired cutoff makes it stale. A missing optional input can degrade the capability while its other inputs remain usable. Existing inputs without limits still work.

## Recover from an incident

| Evidence | Next step |
| --- | --- |
| Required business coverage unknown | Ask the producer for the matching snapshot declaration. Submit a new run after the declaration is recorded. |
| Expired coverage | Obtain a new extraction and its producer-confirmed cutoff. A more recent delivery alone cannot prove business completeness. |
| `sync_failed` or `missing_checkpoint` | Inspect `GET /ontology/sync-runs/{last_completed_sync_run_id}` when present. Correct the file or connection, then submit a new [delivery](connectors.md). |
| `uninstalled_source` | Restore the registered connection and resource, or review a replacement mapping. |
| `expired` with no newer checkpoint | Obtain a new source delivery. Rerunning the same inputs cannot restore freshness. |
| `advanced` | A newer checkpoint exists. Check its delivery time, then run or await the refresh. |
| Failed or cancelled refresh | Inspect `GET /ontology/runs/{run_id}` and any scheduled retry. Correct the cause and refresh the selected binding. |
| `changed_parents` or a blocked parent | Restore the parent pipelines first, then refresh the dependent output against the current endpoints. |
| `missing_optional_inputs` | Confirm the omission is intentional. For example, a missing orders input leaves the open-work measure unavailable. |
| Incompatible input or changed definition | Review the mapping and saved Contract before replacing the selection. |

Repeat the GET after recovery and verify the affected capabilities. The [integration tests](../apps/api/tests/api/test_readiness.py) exercise a failed factory upload, different freshness limits, endpoint changes and recovery.
