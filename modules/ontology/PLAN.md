# Ontology service implementation plan

## Outcome

An FDE installs the same versioned product in two independent environments, maps each customer's sources and proves which capabilities are safe to enable. A product can resolve an object, query a published measure and explain each answer using its source snapshots. An operator can upgrade the mapping, change compute runtime, reproduce an older result and recover from failure without changing business records.

The [metamodel](../../docs/architecture/ontology-metamodel.md), [application write-back](../../docs/architecture/ontology.md) and [runtime design](../../docs/research/ontology-runtime.md) describe the business rules. This plan covers the service under `modules/ontology/`. The [runbook](README.md) describes the current commands and operational limits.

## Ontology and pipeline outputs

The [ontology](../../docs/architecture/ontology.md#datasets-and-the-ontology) defines business identities, properties and relationships. A pipeline can produce a standalone dataset, populate an object type or supply the pairs for a link type. All three have tabular results. The active revision determines which results represent objects or links. The [registry](apps/api/examples/registry.yaml) seeds the initial revision. A key, a measure or a publication alone cannot establish an object type.

The [two read-only views](apps/web/README.md) follow this distinction. The Properties count includes each field of a registered object type, including its reference and label. Foreign keys can supply links. Join table columns and standalone dataset columns stay out of this count. The factory has nine object fields, two link types and two standalone datasets with ten columns and four measures.

Ontology and Pipelines show lineage, data previews and run history. Both views remain read-only. FDEs submit changes through the backend API from their preferred editor. The [management SDK and MCP tools](../../modules/mcp/README.md) use that same API for definitions, sync registration, mapping drafts, bindings, execution and publication.

The current runtime reads mapped Iceberg sources. A future dataset may combine published objects or links with additional sources. That requires pinning the upstream publications as inputs and preserving their lineage. Today a product can already consume a published dataset through the semantic catalog without creating an object type.

## Management API for data population

The [population guide](docs/ontology-population.md) covers the implemented HTTP workflow from approved files, SQL relations and Iceberg tables to queryable objects and links. The spoke stores pipeline versions, property assignments and reviewed publication selections. Managed versions retain a typed plan. The deployment supplies execution profiles and the worker renders the plan for the selected adapter. The [Stage 4 plan](../../docs/development/ontology-sdk-and-mcp.md) uses these operations from Python and VS Code. The [readiness report](docs/readiness.md) evaluates delivery age and application requirements. Stage 2 adds [Value Types](docs/value-types.md), explicit unit normalization and checks on every candidate and refresh. The [source management API](docs/source-semantics.md) records source ownership, timestamp roles and completeness through a declared cutoff. Group deliveries and late corrections follow the [consistent ingestion workflow](docs/consistent-ingestion.md).

## Delivery status

| Area | Implemented in this service | Next acceptance gate |
| --- | --- | --- |
| Ontology metadata | [Management API](README.md#manage-the-ontology), relational revisions, proposal review, activation, rollback and run pins | Authenticated author identity, larger model benchmarks and assisted migrations for incompatible Contracts |
| [Value Types](docs/value-types.md) | Immutable scalar definitions, property and interface references, constraints, canonical units and application checks | Qualify conversions on deployed adapters and benchmark constraint scans on large outputs |
| `PipelineDefinition` | Versioned trusted definitions, typed HTTP drafts, immutable plans and lookup bindings | Verify additional typed operations on deployed adapters |
| Mapping review | Revision-checked drafts, explicit property assignments, [object value comparisons](docs/ontology-population.md#compare-object-values) and [live changeover](docs/ontology-population.md#change-a-live-mapping) with compatible Contracts and schedules | Coordinate breaking changes across application versions |
| Source data | Iceberg catalogs, HTTP registration, [SQL and file syncs](docs/connectors.md), versioned source definitions, [coordinated extracts and ordered change batches](docs/consistent-ingestion.md), retained corrections and tombstones | Benchmark large feeds and qualify additional pipeline shapes |
| [Refresh planning](docs/refresh-planning.md) | Preview impact, select a verified binding and run on-change or fixed-interval policies with pinned dependencies and decision history | Exercise recovery with multiple downstream products |
| [Readiness](docs/readiness.md) | Separate delivery and business coverage ages, per-input limits, source ownership and impact checks during mapping review | Verify shared cutoffs across related source exports |
| API and recovery | FastAPI, PostgreSQL bindings, idempotent queue, lease renewal, bounded local retries, cancellation, replay and publication | Remote job reconciliation, schema migrations and failure telemetry |
| Serving | Published dataset discovery, pinned filters and grouping, chart batches, bounded Arrow extracts, object navigation and the [Python SDK](apps/sdk/application/README.md) | Product integration, identity migrations, multi-output activation, drill-down and measured serving indexes |
| Runtimes | DuckDB and Spark Connect using an installed inventory | Signed Shipyard inventory, resource quotas and multi-node object storage benchmark |
| Write-back | The mapping runner has no action side effects | Authorized, deduplicated requests to owning applications |
| Operations | Local image, Compose stack, fixtures, tests and OpenAPI | Identity, policy enforcement, backup drills, cleanup and release automation |

The sections below describe the target behavior for each area. The [batch pipeline orchestration](../../docs/research/ontology-orchestration.md) workflow now includes [read-only visibility](apps/web/README.md#refresh-status), a [hosted pipeline check](../../tests/integration/verify-refresh.mjs) and [Shipyard deployment](../../deploy/ontology.md). Both schedule modes use committed checkpoints and publication inputs to schedule affected outputs. Finish authorization and event deduplication before enabling actions.

## Delivery sequence and acceptance

Each stage has a testable outcome. Stages 1 and 2 have working HTTP workflows. [Stage 3](docs/consistent-ingestion.md) supports coordinated full extracts, independent producer change feeds, selective refresh of eligible typed plans and comparison against full replay. [Stage 4](../../docs/development/ontology-sdk-and-mcp.md) implements the FDE workflow from writing a pipeline to consuming its publication in Analytics. Serving at scale remains in the backlog. The [mapping workflow](../../docs/research/ontology-ui.md) describes the engineer's experience.

| Stage | Deliverable and dependency | Decision to advance |
| --- | --- | --- |
| 1. Spoke service | Run the product-style FastAPI application, a separate worker, PostgreSQL and local Iceberg. An operator installs approved pipeline definitions and runtime inventory. | Pass the fleet and manufacturer fixtures, missing and ambiguous assignments, duplicate submissions, recovery, replay, cancellation and validation isolation. |
| 2. Capability readiness | Add versioned source owners, timestamp semantics, units, freshness limits, required interfaces and concrete compatibility rules to the installed definitions. Keep definitions separate from binding drafts. | An FDE can see exactly why the historical site report is stale while subject selection remains usable. A changed definition cannot silently reinterpret a previous publication. |
| 3. Consistent ingestion | Group signed-off source extracts and introduce deduplicated change batches, checkpoints and tombstones. Require the identity and time semantics from stage 2. | Compare an incremental correction with a full recomputation on identical inputs. Repeat with a lost commit response, reordered events and a deleted parent. |
| 4. SDK and MCP | Author and publish a pipeline through the Python management SDK and VS Code MCP. Review the application Contract and consume the dataset through the application SDK. | An unchanged Analytics image discovers the dataset and reflects a correction. Another registration stays excluded. A second engineer resumes the work from the spoke. |
| 5. Operational release | Add caller and workload identity, authorization, audit, upgrade automation, retention, observability and runtime lifecycle management. Start this work alongside stages 2 to 4. | Restore a spoke from backup, rotate credentials and prove a caller cannot observe another customer's definitions, jobs or data. Validate offline startup with pinned dependencies. |
| 6. Application actions | Connect versioned product actions and committed event exports after identity, consistent ingestion and replay safeguards are in place. | Demonstrate one request and one eventual business effect across retries. Historical reprocessing produces zero actions. |

**Backlog · Serving at scale.** Benchmark the installed compute matrix on representative data. Compare answers and lineage across engines. Agree on latency, throughput and recovery targets for the intended spoke hardware before adding materialized serving tables.

### Managing the customer's ontology

Follow the [management API plan](docs/ontology-management.md) for the database migration, editor workflow, compatibility checks and rollout.

The [design](../../docs/architecture/ontology-metamodel.md#platform-managed-ontology) makes the spoke responsible for the customer's ontology history. The API imports existing registry definitions once into [versioned relational tables](../../docs/research/ontology-definition.md#relational-storage-and-activation) in PostgreSQL. Keep pipeline mappings separate from business definitions. Use versioned JSON for API requests and exports. An FDE can add a type using existing primitives without a Git repository, database migration or software deployment.

The API supports discovery and review. The management SDK and MCP server share these operations. Resolve each proposal against its base revision, validate the affected types, bindings and Contracts, then activate the reviewed selection atomically. Pin each run to its ontology revision as well as its inputs. Keep the existing [application SDK](apps/sdk/application/README.md) read-only.

**Acceptance test.** From a fresh workstation, a second FDE can recover the installed model, inspect a pending change and continue it. Concurrent edits cannot overwrite each other. Reverting to an earlier selection preserves the intervening history. The [migration checks](../../docs/research/ontology-definition.md#first-implementation-steps) cover all three example installations.

### The mapping lifecycle

A draft has a mutable revision number. An immutable binding captures a customer mapping and the exact installed pipeline. A run fixes the binding ID, runtime configuration, input table UUIDs and snapshot IDs. A publication selects one successful refresh. This separates editing, reviewing a candidate and changing what consumers read.

- **Draft.** Allow partial input selections. Reject stale saves and keep the base binding ID for comparison. Add a field-level diff, structured error paths for all pipeline definition checks and explicit resolution when the base publication changes.
- **Preview.** Sample one mapped input and return evidence for exact and effective-dated lookups. Show source keys, timestamps and matching rows. Unknown counts remain unknown when the sample budget is exhausted. A preview carries no publication authority.
- **Validation.** Execute the entire mapping with the same worker and persisted checks as a refresh. Keep its output available by run ID. A validation run can fail without changing any consumer's data.
- **Refresh.** Recheck the installed definition and pin inputs at submission. Require full validation of those inputs. A routine refresh executes against those pins. Management activation promotes the reviewed candidate after rechecking the selected runs and dependencies.
- **Replay.** Use the original mapping and snapshots. An expired input fails the attempt. Keep replay separate from current data and application actions.

Use `GET /ontology/management/readiness` to compare the latest refresh with the selected publication. The report distinguishes missing optional inputs, source failures, field incompatibilities and age violations. It advises operators while preserving existing application reads. See [diagnosis and recovery](docs/readiness.md).

## Ownership and deployment

| Owner | Responsibility |
| --- | --- |
| Platform engineering | Maintain the metamodel, validators, FastAPI contract, execution adapters and shared tests. |
| Product engineering | Release trusted pipeline definitions, typed inputs and outputs, measures, operation versions and conformance examples. Own shared fixes. |
| FDE | Choose local object types, bind fields, units and relationships, select an installed runtime and validate customer-specific examples. A fork has its own releases. |
| Registrar | Register application instances in the spoke and provide the Contract editor. |
| Shipyard | Supply approved software and compute runtimes. Check deployment dependencies and report readiness. |
| Spoke | Keep ontology definitions, revision history, bindings, identities, source data, credentials, queries, job history, output revisions and audit evidence local. |

The Python API and worker share PostgreSQL metadata and an Iceberg catalog. Raw records and derived relations live in Iceberg. PostgreSQL also supports optional indexed serving copies where measured latency warrants them. The standalone CLI uses its own development ledger. It cannot promote an API publication.

```mermaid
flowchart LR
    Raw[Raw Iceberg snapshots] --> Compute
    Product[Product or FDE] --> API[FastAPI]
    API --> State[(PostgreSQL)]
    Worker --> State
    Worker --> Compute[DuckDB or Spark]
    Compute --> Candidate[Candidate Iceberg snapshot]
    Candidate --> Checks[Schema and grain checks]
    Checks --> State
    API --> Published[Published snapshot]
    Published --> Product
    Shipyard --> Runtime[Installed runtime inventory]
    Runtime --> Worker
```

## 1. Pipeline definitions and customer model

A `PipelineDefinition` specifies a pipeline's version, inputs, transformation, output and supported engines. A named interface describes stable fields, key, nullability, units, relationship cardinality and time basis. A concrete type belongs to a customer. Each source names an owner, natural key, freshness budget, update mode and correction policy. A measure declares grain, filters, dimensions, time basis and valid combinations. Published definitions are immutable. Human-readable names may change. New required semantics require a new version.

Start with typed input and output relations, exact joins, effective-dated joins, composite keys and references. Keep executable SQL in trusted pipeline definitions. Public writes accept a pipeline ID, approved dataset names and typed field selections. Adding executable code or a runtime to the trusted inventory requires deployment access. The management API lets FDEs revise the model against that inventory. The [pipeline operations](docs/ontology-population.md#delivery-order) let FDEs define typed transformations in the spoke. Store the exact `PipelineDefinition` and customer binding with each revision. Resolve dependencies before executing and check actual rows before publication. A missing optional source exposes unavailability. A declared source that becomes unreadable fails the run.

**Acceptance.** A manufacturer supplies the responsible plant on its inspection. A fleet looks up the depot effective at completion. The same report counts an inspection once when two checks fail. Three orders for the first check count as one check with open work. A missing assignment prevents the site report from publishing and leaves subject selection usable.

## 2. Ingestion and replay

All pipelines begin at raw Iceberg snapshots. Reuse a customer table if its retention and feature support meet the pipeline's requirements. Otherwise create a retained copy. Preserve original source keys, event time, ingestion time, source position and extraction ID. Keep every complete export distinct from changes, corrections and tombstones. Group related inputs by a common completed extraction where their consistency requires it. Record the Iceberg table UUID and snapshot ID for every input, the binding revision and resolved runtime. Never substitute the latest snapshot when an input has expired.

The first [connector implementation](docs/connectors.md) uses dlt for SQL, CSV and Parquet and openpyxl for Excel. Operators install approved resources in the registry. Each immutable sync selects one resource. SQL supports manual or fixed-interval reads. Uploads retain the original file and queue a refresh on delivery. Each full refresh advances the PostgreSQL checkpoint after the Iceberg commit.

For future change feeds, preserve the source cursor with each extraction. Use one source transaction per consistent export. Advance checkpoints only after verifying a durable raw commit. Reconcile a lost acknowledgment by batch ID. Recompute affected groups when a late correction changes a historical relationship. Compaction alone must not produce new business events.

**Acceptance.** Move a subject after an inspection, close an order and replay the original report. The current report changes only where intended. The replay reproduces the original figures. A table replacement or expired snapshot gives a specific failure. Test a duplicate feed delivery, a missed interval and a late correction before enabling incremental refresh.

## 3. API, run lifecycle and recovery

Use the product FastAPI layout. Keep request handlers thin, separate Pydantic read/write schemas from SQLAlchemy models, inject services through providers, and export OpenAPI with stable operation IDs. Enable local health checks and use a separate worker for computation. Keep the database connection free during object-store reads and Spark calls.

- Catalog reads expose pipeline definitions, source metadata and installed runtimes. No request can supply arbitrary SQL, a credential, a filesystem path or a Spark URL.
- A binding revision passes structural and source-schema checks. A refresh snapshots current inputs at submission. Replays use a stored definition and its original snapshots. Explicit cross-runtime replays are compatibility tests.
- Submission returns a durable run ID. Reusing a request ID with the same intent returns the original run. A conflicting reuse is rejected. Workers claim jobs under a row lock and release the transaction before computation. Each claim has its own attempt identity and candidate table.
- A worker periodically renews its lease. A replacement can reclaim expired work. An old worker cannot finish a replacement's claim. Cancellation suppresses publication even if an engine finishes late. Extend cancellation to interrupt remote jobs through persisted provider job IDs.
- The worker validates the persisted output. A successful refresh becomes eligible for current reads in one metadata commit. Newer successful submissions take precedence over late finishes. Failed, cancelled, validation and replay runs never displace current results.

**Acceptance.** Submit twice concurrently, race two workers, interrupt a worker after output commit, retry, cancel during computation, finish an old attempt late and verify a single visible result. Exercise API restart, empty sources, cursor validation, unavailable runtimes and invalid bindings. Test in disposable PostgreSQL and on a real Iceberg catalog.

## 4. Identity, relationships and serving

[Object links](docs/links.md) support foreign keys and independently published pairs. The worker checks both endpoints at pinned snapshots. A product can follow either role through the same paged read. The unit of publication remains a single pipeline. Graph-wide atomic publication, relationships with their own properties and multi-hop aggregation remain future work.

Follow the [product read contract](../../docs/architecture/ontology.md#http-between-products-and-ontology). Products request data over HTTP as needed and keep only their own transactional state. Ontology reads the committed facts they expose. The [SDK](apps/sdk/application/README.md) supports queries against a specific published run so an Analytics dashboard and an Explorer follow-up can agree without storing replicas. Analytics now discovers the published semantic catalog in its [builder, reports and assistant](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/README.md#data-and-assistant). Explorer uses the same catalog for source selection and previews. Keep any future serving indexes inside Ontology and justify them with measured workloads.

The [application consumption design](../../docs/architecture/ontology.md#contracts) reserves `ApplicationRequirements` for an application's optional declaration of named inputs and `Contract` for the resources assigned to one application instance. The HTTP API supports curated selections, explicit exclusions and [named inputs](../../docs/development/input-mapping.md). The FDE registers an application instance in [Registrar](../../docs/architecture/registrar.md) and edits its `Contract` there. Ontology validates and stores the `Contract` against the registered instance ID. Runtime enforcement requires an authenticated caller. Pipeline definitions live separately in `registry.pipeline_definitions`.

Start with explicit resource selection for Analytics and Explorer. Validate discovery and direct reads with two application identities against one publication once caller authentication is available. Verify named input resolution with an Inspections workflow that can bind to different local object types.

A subject reference is scoped to its installation and type. Shipyard connects a product to one Ontology endpoint. Callers cannot supply a customer identifier to switch environments. Begin with stable, source-supplied identity and a display label. Product operations retain the reference. Add a durable correspondence registry for migrations, composite source identities and reviewed merges. Require an explicit discriminator for reused keys. Preserve referential history and authority per property. Never infer equivalence from matching labels.

Publish typed observations and reusable measures with source lineage. Check relationship multiplicity before aggregation. Typed filters and grouping currently operate on a single published relation. Extend the query interface with allowed relationship paths and rules for combining measures across overlapping groups. Treat null, zero and unavailable as different results. A user may drill down from an aggregate to the precise observations at that revision. Publish multiple related outputs under one revision before consumers can see any of them. Keep the previous pointer until all outputs validate.

**Acceptance.** A vehicle and batch with the same local number resolve independently. Renaming a vehicle preserves the reference. A missing parent fails with a usable key. Verify a half-open assignment interval at the exact handoff. Recompute totals across overlapping groups. Compare local and distributed results on the same snapshots.

## 5. Compute runtimes and performance

Compare the [storage and synchronization options](../../docs/research/ontology-communication.md#where-to-store-results) against two separate targets. Measure how long a committed source change takes to reach a publication, then measure how quickly products can query that publication. Faster ingestion addresses the first delay. Shared indexes, summaries and query tuning address the second.

Python owns planning and coordination. Execute sets in DuckDB or Spark. Pass Iceberg references to distributed jobs. Use Arrow batches for independent custom transforms and complete, ordered partitions for operations such as signal processing. Declare package version, determinism, keys, units, input layout, output grain and resource requirements for each extension. Record external API responses as raw inputs before relying on them for replay.

Shipyard should publish tested runtime combinations with engine, connector, image digests and capabilities. Resolve a local binding against the installed inventory. Reject unavailable engines, incompatible table features and unsupported operations before execution. Share a runtime across pipelines. Pin each run to its release and drain active runs during upgrades. Support managed endpoints and spoke-hosted Spark on Kubernetes. A run requires no deployment revision.

Kubernetes runs [pipeline images](README.md#pipelines-written-in-python) in a spoke. The service has only a Docker runner so far, for development on one machine. The Kubernetes runner must start the exact digest in the definition, apply the runtime's CPU, memory and time limits, allow no network or credentials, pass the staged files and model questions, and stop the image when a run is cancelled. Pipeline definitions and images stay the same under both. Keep any customer's local setup out of the service.

Measure cold and warm catalog resolution, bytes requested, files opened, planning time, engine CPU, peak memory, spill, network traffic, output verification, end-to-end freshness and concurrent serving latency. Benchmark full reload, incremental correction and replay with skew and small files. Select partitioning, compaction, summaries and PostgreSQL indexes from observed query plans. Compare each optimization against the same fixtures and ownership costs.

**Acceptance.** Run a mixed workload against a REST catalog and object storage with multiple workers and a multi-node Spark installation. Verify no bulk transfer through the hub or Python coordinator. Exercise runtime loss, cancellation and credential rotation. Record thresholds with the deployment owner before approving a production release.

## 6. Write-back and composition

Products own their private transactions. Publish only committed facts. A customer rule can convert a qualifying change into a request to the owning product. Store a stable action request ID, actor, policy version, causal result, status and response. Require the owner to validate, authorize and deduplicate the request. Reconcile a lost response. Map the resulting facts back to the original subject and result without triggering a loop. Rebuilds and analytical replay never send actions.

**Acceptance.** A failed inspection can request a work order for a fleet or quality review for a mill. Retrying after a lost response produces one intended order. An import or replay creates none. Offline downstream systems do not invalidate capture. Test approval, refusal and cancellation independently.

## 7. Release and operations

Run the local stack with private networking. Authentication remains a marked integration point. Before customer exposure, enforce caller identity, installation and source authorization, workload credentials, audit retention, request bounds and runtime quotas. Ship schema migrations with upgrade and rollback tests. Back up the ledger, catalog and retained files together and exercise restoration. Track queue age, expired leases, claim count, validation failures, source lag, bytes scanned, orphan outputs and publication age. Alert when the last valid result is stale.

Follow the [orchestration plan](../../docs/research/ontology-orchestration.md#delivery-order) for verifying refresh outcomes in the shell and downstream products. Store provider job IDs to reconcile ambiguous Spark outcomes before retrying. Retire candidates only after checking references from active jobs, published revisions, replay retention and audit holds. Register signed, pinned images through the existing Shipyard release workflow. Keep the hub limited to compatibility and deployment status.

**Release gate.** Run the independent pipeline fixture, API and worker tests, storage and executor matrix, failure drills and release checks. Then integrate consumers through the published data interface. Preserve each application's private database and upload permissions. The shell and SDK can evolve separately.
