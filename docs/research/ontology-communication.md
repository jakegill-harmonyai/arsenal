# How products consume Ontology

**Decision, 19 December 2026.** [Query Ontology over HTTP per request](../architecture/ontology.md#http-between-products-and-ontology). Products keep their own transactional state and never replicate Ontology data. A shared Python client for the [API](../../modules/ontology/apps/api/openapi.json) is a proposed convenience for Analytics and Explorer. In each spoke, configure the client with the internal [Kubernetes Service name](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/). Keep customer data traffic inside the spoke, consistent with [Shipyard’s networking model](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/requirements.md#networking).

## What the client should promise

[Foundry’s Ontology SDK](https://www.palantir.com/docs/foundry/ontology-sdk/overview) generates application-specific types and functions for the subset of the ontology each application uses. The useful precedent is the contract developers see. Foundry’s SDK documentation does not establish its internal transport.

For Shipyard, distinguish two contracts. [OpenAPI Generator](https://openapi-generator.tech/docs/generators/python/) can generate a Python client for operations such as resolving a publication and reading a run. The [pipeline definition](../../modules/ontology/apps/api/examples/observations.yaml) supplies the meaning and shape of the published rows. For example, `Inspection@1` has a subject reference and a completion time. The [customer registry](../../modules/ontology/apps/api/examples/registry.yaml) maps that subject to a vehicle for a fleet and a production batch for a manufacturer. A product can count inspections by day across both deployments. A vehicle-specific feature would need a stronger requirement.

## Two consumers of the same publication

Resolve the [latest successful publication](../../modules/ontology/README.md#how-an-fde-installs-a-binding) for the operation. Carry its run ID between products when a user wants to reproduce the same answer. The SDK should make that choice explicit and leave storage and indexing to Ontology.

| Consumer | Existing behavior | Intended integration |
|---|---|---|
| [Analytics](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/README.md) | The query engine uses registered PostgreSQL views. The registry starts empty. | Store dashboard definitions. Query the requested measures through HTTP when rendering charts. |
| [Explorer](https://github.com/jakegill-harmonyai/product-catalog/blob/main/explorer/apps/api/src/services/analytics/explorer/dataset/service.py) | The API versions datasets as Arrow files and loads requested datasets into an isolated kernel. | Save the query and run reference with the conversation. Fetch Ontology data on demand and pass temporary results to the sandbox. |

The [current HTTP limits](../architecture/ontology.md#serving-limits-and-performance) make larger analytical queries a serving requirement for Ontology. If measurements justify optimization, [Foundry’s object backend](https://www.palantir.com/docs/foundry/object-backend) illustrates how the platform can maintain shared indexes behind a query API.

## Where to store results

The product’s HTTP call and Ontology’s storage strategy are separate decisions. A dashboard can issue a fresh request every time it opens while Ontology serves thousands of requests from one precomputed result.

| Strategy | What it buys | Cost or limit | Decision for this platform |
| --- | --- | --- | --- |
| Query a publication on demand | Products can ask different questions of the same published data. | Each request depends on Ontology availability and query latency. | Default for both products. |
| Extract a bounded result | Explorer can perform several calculations on the same rows in a sandbox. | Memory grows with the selection. Reopening the analysis requires the original run to remain available. | Temporary input for the active analysis. |
| Materialize a shared result | A pipeline computes joins or measures once and persists a versioned result in Iceberg. | Refreshes take compute and storage. Results reflect the source snapshots selected for the run. | Already used by Ontology publications. |
| Maintain an indexed table or summary | Ontology can accelerate a frequent lookup or aggregation for all consumers. | Index maintenance, correction handling and extra storage. A summary supports only the detail it preserves. | Consider inside Ontology after measuring the workload. |
| Cache a query result | Repeated identical requests can reuse an answer. | Requires a cache key covering the published run, query and access scope. Retention and permission changes require invalidation. | Consider inside Ontology only if repeated queries justify it. |
| Materialize selectively in a product | Analytics could keep a reporting table in its own PostgreSQL database and query it during an Ontology outage. | The product would need to synchronize, reconcile, secure and expire its copy. Two products could answer from different runs. | Alternative considered and deferred. The current design rules out durable product replicas. |

A [materialized view](https://learn.microsoft.com/en-us/azure/architecture/patterns/materialized-view) is a derived result that can be rebuilt from its inputs. For example, the [local PostgreSQL experiment](ontology-case-study.md#local-postgresql-experiment) reduced the rows entering a 30-day aggregation from 30,000 to 1,500 by storing daily site totals. The test measured query execution and excluded refresh and storage costs. It illustrates a candidate optimization for Ontology. It does not establish a production bottleneck.

### What the SDK would expose

- **Query** a named measure or object, optionally at a specific published run. A dashboard can use one run across its charts.
- **Extract** selected rows from that run for a bounded computation. A later request can reuse the query definition and run reference while the publication is retained.
- **Materialize** describes work for an Ontology pipeline or serving process. The product SDK has no operation to synchronize a local database. If a future offline product requires a replica, revisit that decision explicitly and have the platform own the synchronization machinery.

These are design concepts. The [existing API](../../modules/ontology/apps/api/openapi.json) supports previews, current publication queries and object lookups. See the [serving limits](../architecture/ontology.md#serving-limits-and-performance) for the remaining work.

## How to keep data current

Choose **what changes to move** separately from **when to move them**. A scheduled refresh can process either a complete export or only recent changes. A notification can trigger either approach.

| Data movement | Suitable when | Recovery and correctness |
| --- | --- | --- |
| Read an existing Iceberg snapshot | A customer already publishes compatible, retained tables. | Pin the table UUID and snapshot ID. Check retention before relying on historical reads. |
| Replace from a complete export | The source is small enough to reread or provides no reliable change history. | Validate the complete candidate, then switch the published run in one step. A partial export must never imply deletions. |
| Pull incremental changes | The source exposes a durable change position or ordered change log. | Record the checkpoint after a durable commit. Include edits and deletes. An increasing record ID alone misses corrections. |
| Consume change data capture (CDC) | Updates arrive frequently and a source can emit committed inserts, updates and deletes. | Deduplicate retries, detect gaps, recompute affected groups and support a full rebuild after a missing interval. |

Ontology currently [refreshes complete results](../../modules/ontology/README.md#operational-limits). A sync can [load only new rows](../../modules/ontology/docs/connectors.md#load-only-new-rows) from a table that only gains rows. Reading changed rows and CDC are [planned options](../../modules/ontology/PLAN.md#2-ingestion-and-replay). Even with incremental ingestion, Ontology can initially recompute the complete result from the updated inputs.

**Refresh triggers.** Start with an explicit refresh request. A schedule or polling a source revision can bound the delay before new work starts. A future source event can signal that an export is ready. A separate publication event could tell an open dashboard that a newer result exists. It would carry identifiers, and the dashboard would read through HTTP. Products need no background synchronization worker.

### A correction across two products

1. Analytics opens the fleet dashboard on run A. North has two failed checks. One check has three open orders, so `checks_with_open_work` is one.
2. Work Orders closes one order. Its own database records that transaction immediately. The next refresh still counts one check with open work because two orders remain open.
3. The last two orders close. Ontology ingests the changes and computes a new result. A failed refresh leaves the last successful publication available, subject to the agreed freshness budget.
4. Once the new result is published, a fresh dashboard shows zero. Explorer following a link to run A should still show one. If run A has expired, report that the historical result is unavailable.

The [fleet fixture](../../modules/ontology/apps/api/tests/api/test_service.py) demonstrates the original count, a later refresh and replay. The cross-product handoff is a proposed acceptance case. Measure source-to-publication delay separately from request latency. Faster HTTP responses cannot make a delayed source export arrive sooner.

## When gRPC or events help

- **gRPC** supports [unary and streaming calls](https://grpc.io/docs/what-is-grpc/core-concepts/). Keep HTTP for lookups, publication metadata and run status. If large result transfers become a measured bottleneck, evaluate [Arrow Flight](https://arrow.apache.org/docs/format/Flight.html), which streams Arrow record batches over gRPC.
- **Events** could reduce notification delay. Consumers should tolerate duplicate delivery and reconcile against the publication API after a missed notification. [Microsoft’s architecture guidance](https://learn.microsoft.com/en-us/azure/architecture/microservices/design/interservice-communication) discusses these tradeoffs.
