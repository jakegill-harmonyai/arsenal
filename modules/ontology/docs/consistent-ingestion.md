# Stage 3 — Consistent ingestion

## Outcome

An FDE can tell which ERP export supplied a report and reproduce that report after the ERP changes. Production orders, lots and inspections can form one extraction group. If the inspection export fails, the platform keeps using the previous complete group. An unrelated shift calendar continues to refresh independently.

[Source definitions](source-semantics.md) describe record identity, time roles and the producer's coverage. A group adds a distinct guarantee. Its members become eligible for use together. Three recently delivered tables can still describe different business states.

## Delivery plan

The management API supports [coordinated full replacement](#management-api) and [producer batches](#producer-api). The first incremental transformations cover typed projections, filters, conversions and terminal counts. See [execution limits](#execution-limits) for the remaining work.

| Sprint | Deliverable | Evidence needed to advance |
| --- | --- | --- |
| 3.1 | Consistent groups of full extracts | Concurrent changes cannot split a supported SQL snapshot. A missing file, failed member or interrupted commit leaves every previous checkpoint intact. |
| 3.2 | Incremental ingestion | Capture the source's ordered position, extraction identity and batch identity. Deduplicate retries and advance the cursor only after durable writes. A lost acknowledgement cannot duplicate or omit records. |
| 3.3 | Corrections and deletions | Apply producer-specific ordering and correction policies to natural keys. Preserve original facts and explicit deletion records. A delayed update cannot resurrect a deleted parent. |
| 3.4 | Incremental transformations | Track affected keys, effective intervals, groups and linked outputs. Recompute those results while retaining a full rebuild path. A site correction moves only the relevant historical inspections. |
| 3.5 | Recovery and equivalence | Compare the incremental result with a full rebuild from the same evidence. Repeat with reordered and repeated deliveries, worker loss, deletes and expired pins. Verify exact historical replay or an explicit failure. |

Keep the management API as the authoring surface. The pipeline views remain read-only. Each sprint retains full replacement as the default and preserves existing independent syncs. Streaming, log-based CDC, new compute runtimes, SDK and MCP authoring are separate work.

## 3.1 — Workflow

1. Register approved [connections, resources and syncs](connectors.md). Choose the smallest set that must agree. Give each sync a single writer. Members of one group use one SQL connection or form a producer-coordinated file export.
2. Create a named group of at least two idle syncs. Membership is fixed for this first release. Schedule SQL pulls at the group level or submit them manually. File deliveries require explicit submission. Reject overlapping groups, independent member runs and competing schedules.
3. Submit a unique request ID for the export. For SQL, read all approved relations through one connection under a consistent snapshot. Fail closed when the database cannot supply it. For files, stage bytes individually, then submit a manifest naming every member and its exact digest. Submitting the manifest is the producer's confirmation that the files belong together.
4. Keep the original source version and completeness statement per member when provided. Group membership cannot prove how current the data is. Keep application and source age limits independent.
5. Inspect the extraction, member run IDs, failures and exact output snapshots. Retry an uncertain submission with the same request ID and same intent. Use a new ID for a corrected export.

A group cannot make unrelated databases transactionally consistent. For a cross-system export, the producer must coordinate the extraction upstream and deliver the resulting files together. Do not group unrelated feeds only because they share a schedule.

## Management API

Upgrade the API and all ingestion workers before creating the first group. The API creates four additional PostgreSQL tables on startup. An older worker could claim one member independently. Existing syncs keep their current behavior until grouped. Group membership and its schedule are fixed at creation.

### SQL

For example, register two idle syncs named `orders` and `lots` on the same ERP connection. Create the group with `POST /ontology/extraction-groups`.

```json
{"name":"erp","syncs":["orders","lots"],"interval_seconds":900}
```

The first scheduled extraction is due immediately. Omit the interval for manual operation. To submit a manual export, send `POST /ontology/extraction-groups/erp/extractions` with a fresh request ID.

```json
{"request_id":"1f2c62c8-22c3-4ca4-bb7c-d9e38903d803"}
```

| Connector | Source requirement |
| --- | --- |
| PostgreSQL | A single repeatable-read transaction covers all data reads. |
| SQL Server | Enable snapshot isolation on the source database. The reader requests SNAPSHOT and fails if unavailable. |
| MySQL | Use InnoDB base tables. The reader checks the engine and uses repeatable read. |
| SQLite | The reader opens the file read-only and starts an explicit transaction before the first data read. |

Keep the group small enough for the source to retain the transaction during extraction. The API does not change database settings.

### Files

Create a group of file syncs without an interval. For each member, send its original bytes as `application/octet-stream` to `PUT /ontology/extraction-groups/{name}/files/{sync}` and retain the returned `sha256`. Staging a file does not queue work. The [upload limits and shared storage](connectors.md#runtime-and-recovery) apply to each member.

For a file group called `quality`, submit the complete manifest to `POST /ontology/extraction-groups/quality/extractions`. Replace the sample digests with the receipts from that export.

```json
{
  "request_id": "55f378e6-a4e4-46d1-9017-70a17ab13648",
  "files": {
    "inspections": "2e558a3419ae1c9c9e448e8ed035363556711143876291af5c522531b46885fb",
    "cells": "78e5594d96fc90ca0ae386544e2b3e3a36e93bc760b36c9c76d0e56b7a913520"
  },
  "coverage": {
    "inspections": {"source_version": 1, "complete_through": "2026-01-05T12:00:00Z"}
  }
}
```

Both SQL and file requests accept optional `coverage` keyed by sync name. Each assertion requires the current [source definition](source-semantics.md) for that table and a cutoff with an explicit time zone. Omit coverage when no cutoff is known. A digest confirms file identity. Only the producer can confirm that the files reflect one business state.

### Trace a report

1. Look up `GET /ontology/publications/{pipeline}` or `GET /ontology/runs/{id}`. The `extractions` map gives each grouped raw table's extraction ID. Independent inputs have no entry. A replay retains the original IDs.
2. Follow the ID with `GET /ontology/extractions/{id}` for the exact member run IDs, snapshots, coverage and any errors. Use `GET /ontology/extraction-groups/{name}/extractions` for history, newest first. Supply `before` and `limit` to page through older attempts.
3. Use `GET /ontology/extraction-groups` to inspect membership and first successful delivery. The `ready` flag means that a complete set exists. Check the latest attempt and [readiness](readiness.md) separately for failures and stale data. An uncertain submission can be retried with the original request ID and unchanged manifest. A failed export needs a new request ID to run again.

## Commit and recovery

- Persist membership, request identity and the member runs in PostgreSQL. Reserve the whole group in one transaction. A worker claims the group as one job, renews its lease and checks ownership before publishing. Competing workers cannot process individual members.
- Stage the full extractions into the existing Iceberg destinations. Verify destinations, schemas, ownership and snapshot IDs. Keep the old PostgreSQL checkpoints visible until every member succeeds. On the first grouped run there is no verified group yet. Keep already published outputs readable and withhold new grouped selections until the first complete set.
- Commit all member statuses, coverage and checkpoints together. Manual runs, change candidates, previews and the scheduler must use the registered checkpoint set. Direct readers of raw Iceberg heads are outside this guarantee. Each pipeline still publishes its own validated output.
- On a partial Iceberg commit, retain the last complete set. A retry must never combine a previously committed SQL table with a fresh read from a different transaction. Reconcile a complete, verifiable attempt or restage the entire group. Keep historical snapshots needed for replay.
- Surface one failed extraction and the member responsible when known. Preserve unrelated schedules and existing publication pins. A failed attempt can degrade readiness while the prior complete data remains usable within its age limits.

## Acceptance checks

- Stage a partial file set. Verify that a missing, extra or mismatched file cannot queue a group. Deliver a malformed replacement and prove that the previous snapshots still serve a pipeline. Correct it and verify all pins advance together.
- Change a related SQL row after the first table has been read. Verify the second read sees the same source transaction. Exercise the actual database connector and a group interval.
- Retry the same request before and after completion. Reject changed content, overlapping membership and direct member writes. Exercise competing workers and an interrupted commit.
- Confirm a run pins one complete set across primary and lookup inputs. Replay the old run after replacement and compare its result. Verify ordinary syncs and previously published results still work.
- Regenerate OpenAPI and read-only browser types. Run the API, compatibility and web checks with isolated storage. No installed spoke changes are needed.

## Stages 3.2 through 3.5

### Incremental delivery

Begin with an independently managed, unscheduled sync and a complete Iceberg baseline. The source owner declares an append or change feed and a stable natural key. A producer can read a SQL change table or an external export and send a bounded batch to the management API. The producer owns the extraction boundary. Existing SQL pulls and file uploads still replace whole tables by default.

Each batch identifies the source definition, base snapshot, producer extraction, unique batch and ordered range. Require the previous committed position as the start of that range. Reject gaps between batches and conflicting retries. One queue claim owns the raw changes and the updated current table. Retain the previous checkpoint until both Iceberg commits are verifiable. A retry after an interrupted commit must recover those same snapshots.

### Corrections

Delivery order and business revision are different. Keep the ordered events, including tombstones, in an Iceberg journal. Materialize only the winning revision of each natural key. A late revision cannot undo a newer correction or resurrect a deleted row. Enforce the declared append and correction policies. Keep the original baseline and source snapshots for replay.

### Transformations and verification

An eligible typed refresh can reuse a successful publication with the same mapping, runtime and ontology revision. Compare mapped inputs under their original and new pins, including time-dependent lookup results. Recompute affected keys or both sides of a group move and carry forward untouched output. Validate the complete result, including link endpoints. Rebuild when safe reuse cannot be established. A replay always runs the full transformation against the original pins. Compare its rows with the incremental result and fail visibly on divergence or unavailable evidence.

Exercise lost acknowledgements, interrupted writes, repeated and reordered changes, expired pins, source constraints, late deletions, old and new effective intervals and full rebuild equivalence. Keep the UI read-only and use Shipyard to roll out the changed local runtimes after verification.

## Producer API

1. Create an independent sync without a schedule and land a complete baseline. Verify the producer can start delivering from that exact export. For a pre-existing sequence, the first batch starts at zero and ends at the first delivered high-water mark. Positions can be sparse. The producer attests to complete coverage of the submitted range.
2. Register the [source definition](source-semantics.md) with `update_mode` of `changes` or `append`. Use a unique, non-null natural key of strings, integers or timestamps. For temporal assignments, include the start of the effective interval in the key. Choose the correction policy before sending events.
3. Read `GET /ontology/syncs/orders/batches`. Copy the returned `cursor` and `checkpoint.snapshot_id`. Supply the current source version. Each new submission needs a unique batch UUID. Related batches can name the same producer extraction UUID.
4. Send the following example to `POST /ontology/syncs/orders/batches` for an orders table with columns `order_no` and `quantity`. Replace the example IDs, version and position with the producer's actual values.

```json
{
  "batch_id": "3b4e4e84-fa61-42f7-9851-50d5d1c1fd51",
  "extraction_id": "fac88b91-888b-4a15-834c-ae9f05fa13c5",
  "source_version": 1,
  "base_snapshot_id": "3825032198516429",
  "after": 0,
  "through": 102,
  "events": [
    {"position": 101, "revision": 3, "op": "put", "row": {"order_no": "A1", "quantity": 40}},
    {"position": 102, "revision": 5, "op": "delete", "row": {"order_no": "B2"}}
  ]
}
```

A 202 receipt gives a sync run ID. Poll `GET /ontology/sync-runs/{id}` or read the batch history with optional `before` (exclusive run ID) and `limit`. The checkpoint and cursor advance together only after success. Retry a lost response using the identical batch ID and events. Reordered events are normalized by position. Reusing an ID with different content, skipping the committed cursor or competing with another delivery returns 409. A corrected submission after a failed run needs a fresh ID. An optional `complete_through` declares business coverage separately from the cursor.

Each request carries 1–500 events, at most 32 MiB in canonical JSON. Positions are unique within the batch, greater than `after`, and end at `through`. Revisions are positive and increase per natural key. The baseline precedes revision one. The worker ignores stale revisions while retaining them as unapplied journal entries. Repeating the current revision under a new event is a conflict. Only a higher revision can recreate a deleted key. A put supplies all columns, including explicit nulls. A delete supplies only the natural key. Use ISO timestamps with the source column's time zone convention and decimal strings for exact decimals.

Append and no-correction feeds accept inserts only. For change feeds with replacement or supersession, a higher revision supplies the new current state. The journal preserves the original event payload and operation in both cases. After the first successful batch, changing the identity, mode or correction rule, replacing the full baseline or joining a full extraction group requires a new sync. A rejected first batch still allows a corrected baseline. An extraction UUID on independent batches records provenance. Only a full extraction group provides cross-table atomic visibility.

## Execution limits

- The producer reads the upstream changes. SQL log capture, polling for deltas and incremental extraction groups remain outside this implementation.
- The worker validates baseline uniqueness once, checks relevant keys against the prior journal, and rewrites affected Iceberg files. Keep the journal, baseline, pinned snapshots and shared upload storage. Deploy the updated API and workers together before sending batches.
- A typed, key-preserving chain of projections, filters or conversions can reuse unchanged output rows. A final count can handle joins and effective lookups before grouping. Affected keys include the old and new groups after a move. The comparison can scan both mapped inputs. Each run still writes and validates a complete candidate. These are selective transformations, with no guarantee of lower scan or storage cost.
- Other plans, arbitrary SQL, changed runtimes, missing reusable prior snapshots and first runs use full execution. Link outputs always check endpoint membership. A failed validation leaves the published result untouched. Independent pipeline outputs publish separately.
- Run and publication details include `batches` by raw table and, when reuse occurred, `incremental.base_run_id` and `incremental.affected_keys`. Submit a replay with `POST /ontology/runs/{id}/replay` and a fresh `request_id` to verify an incremental result. The worker rebuilds using the original pins, compares both directions with duplicate counts and fails on missing evidence or different rows. Replay never publishes.

See the [batch and replay tests](../apps/api/tests/api/test_batches.py) and [full extraction tests](../apps/api/tests/api/test_extractions.py).
