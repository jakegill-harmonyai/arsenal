# Source definitions and business coverage

The inspection export arrived at 08:00. Quality confirms it includes all inspections through 05:00. At 08:10 the delivery is ten minutes old and its business coverage is three hours and ten minutes old. A one-hour coverage requirement makes the inspection report stale. Lot selection can still be ready.

## Define the source

Register the [raw table](ontology-population.md#register-a-source) and land its first snapshot. Read `GET /ontology/sources/raw.erp_inspections` for the columns and snapshot. Copy `snapshot.uuid` into the definition. For a managed sync, this endpoint returns the successfully committed checkpoint.

Send the following body to `PUT /ontology/management/sources/raw.erp_inspections`, substituting the actual UUID.

```json
{
  "table_uuid": "35c5d91f-a7b2-4db5-887b-12004c52fb13",
  "expected_version": 0,
  "owner": "Quality",
  "natural_key": ["inspection_no"],
  "update_mode": "snapshot",
  "correction_policy": "replace",
  "timezone": "America/Detroit",
  "event_time": "inspected_at",
  "modified_at": "recorded_at",
  "max_coverage_age_seconds": 3600
}
```

Read the latest definitions with `GET /ontology/management/sources`. Append a table name to read one definition and add `?version=1` for history. To revise it, send the complete definition with the last version as `expected_version`. A conflicting edit returns 409. Every version belongs to the registered table UUID. Re-register the definition if the table is replaced.

| Field | Meaning |
| --- | --- |
| `owner` | Team accountable for the data. This is descriptive and grants no permissions. |
| `natural_key` | Ordered source columns identifying a record. The API checks column names and rejects repeated key members. It does not scan every row for uniqueness. |
| `update_mode` | How the producer presents records. Choose `snapshot`, `append` or `changes`. |
| `correction_policy` | A producer replaces rows, supplies superseding records or makes no corrections. Choose `replace`, `supersede` or `none`. An append-only producer cannot replace records. |
| `event_time`, `modified_at` | Optional columns for when the business event occurred and when the source changed it. |
| `valid_from`, `valid_to` | Optional pair of distinct columns for an inclusive start and exclusive end. For example, a cell assignment can have an open end. |
| `timezone` | IANA business time zone, default UTC. All clock columns must already be Iceberg instants with a time zone. Normalize ambiguous local times upstream. |
| `max_delivery_age_seconds` | Optional delivery age limit. The tighter of this and the applicable refresh policy limit applies to readiness. |
| `max_coverage_age_seconds` | Optional age limit for the producer's completeness statement on this table. |

The update and correction conventions describe the producer. Syncs still replace the whole raw table. Time roles describe the columns and do not change an existing pipeline's joins. Source versions are independent of the business ontology revision, so changing an ERP owner requires no change to the Inspection object type.

## Declare coverage

A producer may know that all inspections up to a cutoff have arrived, even when no inspections occurred during a shift. Preserve that statement separately from event timestamps. Never infer it from the latest row or the delivery time.

For an existing raw snapshot, read its UUID and snapshot ID and send them to `PUT /ontology/management/sources/raw.erp_inspections/coverage` with the current source version. The snapshot ID is a decimal string.

```json
{
  "version": 1,
  "table_uuid": "35c5d91f-a7b2-4db5-887b-12004c52fb13",
  "snapshot_id": "912301886733284355",
  "complete_through": "2026-12-21T05:00:00-05:00"
}
```

The cutoff must have an offset and cannot exceed the snapshot commit or the current time. Repeating the same declaration is safe. Changing a recorded cutoff returns 409. Deliver a corrected snapshot for new evidence. Read the current statement with GET on the same path. A 404 means there is no statement for the current version and snapshot, or the source is unknown.

For subsequent deliveries, send `source_version` and `complete_through` together with the existing request ID. Use query parameters for `POST /ontology/syncs/{name}/uploads` and JSON fields for `POST /ontology/syncs/{name}/runs`. The worker records coverage and advances the checkpoint in one PostgreSQL transaction. A failed extraction leaves the previous evidence intact. Reusing the request ID with a different cutoff or source version returns 409.

Scheduled pulls have no automatic producer statement. Use the snapshot endpoint after delivery. If the pipeline ran before the declaration, request a fresh run. Metadata changes alone do not trigger an on-change refresh. A manual refresh can capture a new statement on the same snapshot.

## Check the result

A candidate, scheduled refresh or manual run captures the source definition and available coverage at submission. The run detail exposes `source_semantics` by raw table alongside its input snapshots. A replay reuses the original evidence, including absent evidence. Later declarations and new source versions apply to subsequent runs. An old declaration never transfers to a different snapshot or version.

Use the [readiness report](readiness.md) to assess the currently served run. A source limit applies to every resource using that source. An application input can independently request `max_coverage_age_seconds` for **every** contributing source, including lookups and link dependencies. If only inspections need this guarantee, set it on the inspection source. A new required limit on an existing input needs a new capability version.

## Upgrade

Drain old workers, start the new API to create the source, coverage and run association tables, then start the updated workers. Upgrade Registrar before sending Contracts with coverage limits. Old runs retain their original evidence. No timestamps are backfilled. See the [HTTP tests](../apps/api/tests/api/test_source_semantics.py) for refresh, replay and recovery scenarios.
