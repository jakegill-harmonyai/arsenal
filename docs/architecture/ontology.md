# Ontology and application write-back

**Every product can consume business data from the ontology and contribute new facts through its own transactional store.** A forward-deployed engineer (FDE) decides what those facts mean for a customer and how they connect to other products.

An inspector records a failed check. At a manufacturer, that result may identify a quality issue on a production batch. At a fleet operator, it may lead to a work order for a vehicle. The same Inspections release supports both workflows. Its schema needs to describe the inspection, the subject and the result. It needs no knowledge of either downstream workflow.

This document describes the proposed data architecture for the [product vision](vision.md). The [application shell](shell.md#application-installation) already hosts Analytics and AI Search locally. Each has its own PostgreSQL database. Analytics now consumes the published semantic catalog. Generic AI Search integration and automated actions remain future work.

The [proposed metamodel](ontology-metamodel.md) defines what a product can require, what the FDE binds and how to validate each capability. The first startup imports customer types and links from the registry. FDEs can discover and revise the resulting model through the [management API](../../modules/ontology/docs/ontology-management.md). PostgreSQL holds the versioned metadata. Iceberg holds the raw and published records.

## How data moves through a spoke

```mermaid
flowchart LR
    Sources[Customer systems] --> Raw[(Raw Iceberg tables)]
    Raw -->|Pinned snapshots| Mapping[Data mapping layer]
    Mapping --> Ontology[Objects and relationships]
    Ontology -->|Subject and context| Inspections
    Inspections -->|Commit results| Results[(Inspections database)]
    Results -->|Published facts| Raw
    Ontology -->|Findings| Rules[Customer automation]
    Rules -->|CreateWorkOrder| WorkOrders[Work Orders API]
    WorkOrders -->|Commit order| Orders[(Work Orders database)]
    Orders -->|Published facts| Raw
    Mapping --> Datasets[Published datasets]
    Ontology -.->|Planned input| Datasets
    Datasets --> Analytics
    Datasets -.->|Planned| AISearch[AI Search]
```

An **object** represents a business entity with a stable identity. A **relationship** connects objects, such as an inspection and the vehicle it covered. A **mapping** defines how a source record supplies an object, property or relationship. Customer systems and application databases can both supply records.

Each application owns its transactions, validation and private state. It publishes selected facts through a versioned output contract. A product might expose a read-only database view or publish an export. Publishing inspection results leaves drafts and other private records under the product's control.

Every pipeline starts from raw Iceberg tables on object storage. An existing Iceberg table may supply a retained snapshot directly. Ingest other sources before applying business mappings. Record the selected snapshots and mapping revision so the same inputs can be replayed. The [runtime proposal](../research/ontology-runtime.md) separates the storage provider, execution engine and serving choices from the application's data requirements.

The proposed [connector model](../research/ontology-connectors.md#connector-model) covers both scheduled reads and batches delivered by external producers. A connection identifies the customer system or producer. A sync selects a resource on that connection and maintains its raw dataset. For example, each plant can configure its own connection using the same SQL Server connector. A custom PLC collector can deliver readings through the shared Batch Ingestion connector.

The [batch orchestration plan](../research/ontology-orchestration.md) keeps sync schedules separate from pipeline refresh policies. Once a raw checkpoint advances, the spoke can identify the affected outputs and wait for any upstream publications they require. FDEs configure this through the backend. The UI explains the resulting decisions.

Shipyard checks software dependencies and delivers workloads. Kubernetes runs them, and it will also run the images of [pipelines written in Python](../../modules/ontology/README.md#pipelines-written-in-python). The agent reports workload health to the hub. The shell presents the applications in one workspace. Ontology and the applications evaluate business data requirements inside the spoke. Customer records, credentials, assignments and runtime queries stay there.

## Datasets and the ontology

A dataset answers a question at a particular grain. The ontology describes business entities, their properties and how they relate. The same spoke service publishes both. Publishing a dataset gives applications a queryable result without adding a business entity to the ontology.

| Output | Example | Where to inspect it |
| --- | --- | --- |
| Object type | One inspection, identified by its reference, with a completion time | Ontology → Object types → Inspection |
| Link type | A production lot and a gauge used to inspect it | Ontology → Link types → Inspected With |
| Dataset | One row per site with counts of failed inspections and failed checks | [Ontology → Datasets](http://127.0.0.1:5391/ontology?section=Datasets) → Failures by site → View schema |

The site key identifies a row in that report. Creating a Site object type would require its own identity and definition. The report's measures belong to its columns. Analytics can query them through the semantic catalog, and another application can consume the same publication.

A dataset may draw on ontology facts, additional sources or both. For example, a future pipeline could join inspections to an ERP shift calendar to calculate failures by shift. That dependency belongs in lineage. The current [factory pipeline](../../modules/ontology/apps/api/examples/inspections.yaml) reads mapped ERP inputs directly. Reading a published object set as a pipeline input remains future work.

[Foundry](https://www.palantir.com/docs/foundry/pipeline-builder/navigation) groups datasets, object types and link types as distinct pipeline outputs. [C3 AI](https://docs.c3.ai/docs/platform/8.12/topic/di-data-map-transform-source) distinguishes source schemas from application entity types. Our Ontology view lists both, with datasets kept apart from the business definitions. The Pipelines view shows how each output is built.

## Contracts

**Design decision.** [Registrar](registrar.md) owns application registration and the Contract editor in the spoke. Ontology validates and stores the Contract for each registered instance. Enforcement requires future caller authentication. The application decides how to use that data. Shipyard deploys the software and supplies the service address. The shell hosts the application. Neither needs a route for configuring dashboards, agent sources or business inputs.

Use the same names in the backend, API, SDK and frontend.

| Name | Owned by | What it describes |
| --- | --- | --- |
| `PipelineDefinition` | Pipeline author | How a versioned pipeline transforms inputs into an output. The definition for *Failures by site* produces one row per site. |
| `ApplicationRequirements` | Application author | What a capability needs across installations. Inspections can require an inspectable subject without naming a customer's object type. |
| `Contract` | FDE in the spoke | What Ontology provides to one application instance, how named inputs are satisfied and what is excluded or unavailable. |

The development services implement `PipelineDefinition`, resource selection and [named input mapping](../development/input-mapping.md). Analytics can discover resources without declaring named inputs. A reusable dashboard can also depend on a versioned dataset input. Runtime checks evaluate the same `Contract` that the FDE edits. Several Contracts can include the same publication without copying it or changing its pipeline.

In **Registrar → Applications**, an FDE opens an application's **Contract** to answer three questions.

| Question | What the Contract shows |
| --- | --- |
| What does the application need? | Any named inputs declared by a feature, including which are required or optional. Omit this section when the application has no named inputs. |
| What does Ontology provide? | The datasets, object types and link types selected for this instance, with the local resource assigned to each named input. |
| What is not provided? | Resources the FDE excluded and any unfulfilled inputs. Show whether a compatible resource is missing, available but unassigned, or incompatible. |

For example, excluding *Production plan* from Explorer is an intentional choice. A missing inspection subject blocks inspection capture. An omitted optional link leaves only the feature that relies on it unavailable. Flag a gap only against a declared requirement. Keep unrelated catalog entries in the resource picker.

The application owns its saved uses of those resources. A credential authenticates the caller. Rotating the credential leaves the Contract unchanged.

### Two ways to consume data

| Pattern | What the application knows when built | What the FDE chooses in Registrar | What stays in the application |
| --- | --- | --- | --- |
| Discovery | The kinds of resources and query operations it supports | Which resources this instance can discover and read | Dashboard fields, report filters and the sources selected for an individual agent |
| Named inputs | A versioned interface and named inputs for a capability | Which local types, properties and links satisfy each input | Business rules, workflows and transactions |

**Start with discovery for Analytics and Explorer.** An FDE shares *Failures by site* with both applications and *Production plan* with Analytics alone. Analytics can offer both datasets in its picker. Explorer can offer only the first to its agents. Publishing a new dataset leaves both selections unchanged. An application can narrow its selection further. A saved chart or agent setting cannot expand the Contract.

**Declare named inputs for reusable capabilities.** In the [Inspections example](ontology-metamodel.md#one-application-two-contracts), the developer declares a required `subject` that implements `Inspectable@1` with a stable reference and a label. The FDE selects `ProductionLot` at a factory or `Vehicle` in a fleet and confirms which properties supply those values. Inspections asks for `subject` in both environments. An optional location link may remain unassigned. If a required input is missing or incompatible, the application identifies the affected capability and leaves unrelated work available.

These patterns describe how a feature reads data. An FDE need not choose a mode. A general analytics workspace can discover datasets while a packaged dashboard asks for particular measures.

### How a Contract applies at runtime

1. **Develop.** The product team specifies supported resource kinds and declares any named inputs in `ApplicationRequirements`. Developers use the same generic client with a local Contract and sample resources.
2. **Configure in the spoke.** Register the instance in Registrar and open its Contract. Compare any `ApplicationRequirements` with local definitions and explicitly select what to share. Preview a known record or result, then save the selection. A change to that selection requires no Shipyard revision.
3. **Select the Contract.** The [implementation plan](../development/ontology-contract-consumption.md) configures each backend with the local Ontology URL and the application ID from Registrar. Two instances of the same image can use different Contracts. Ontology loads the saved selection locally on each request.
4. **Read.** The backend requests the available catalog. Ontology applies the Contract to discovery, direct reads, queries, extracts and link traversal. Following a link requires the link and both endpoint types. The client transports requests without inferring which application is running.
5. **Change or withdraw.** Removing a dataset from one Contract leaves the publication and other Contracts intact. The affected product reports unavailable data on the next read and preserves the saved reference for repair. A Contract records availability. It provides no evidence that a particular chart or user queried the data.

### What works today

The [Python client](../../modules/ontology/apps/sdk/application/README.md) uses the application's configured base URL. The [application routes](../../modules/ontology/apps/api/src/routes/ontology/applications.py) apply saved selections to discovery, queries, batches, extracts, direct object reads and link traversal. Registrar uses the full installation inventory for editing and previews. Authentication, service identity and user identity remain deferred.

**First acceptance case.** Give Analytics and Explorer separate Contracts in the same factory installation. Include *Production plan* in the Analytics Contract alone. Verify that Explorer can neither list it nor query it by a known ID. Share it with Explorer, confirm a read, withdraw it and repeat both checks. Analytics must keep working throughout, with no redeployment or changes to either pipeline.

## HTTP between products and Ontology

**Decision.** Each product backend reads Ontology over HTTP when a request needs business data. Use the [OpenAPI contract](../../modules/ontology/apps/api/openapi.json) inside the spoke. The browser calls its product API. The hub stays outside the request path.

Products persist only the transactional state they need to operate. They can store object references, query definitions and run IDs as part of that state. They never maintain replicas of Ontology data. In the other direction, Ontology can read committed facts that a product exposes through its [output contract](#what-a-product-declares).

The SDK should support fetching related data in one request where possible. Resolve the current publication once per operation. When a user wants to reproduce an earlier result, request the recorded run. If the service or run is unavailable, tell the user which result cannot be loaded. Never silently substitute a newer run.

Configure each backend with the spoke-local service URL. For example, a Kubernetes Service named `ontology-api` exposing port 8000 in the same namespace could use `ONTOLOGY_URL=http://ontology-api:8000`. Shipyard resolves the declared service binding into that URL. Each installation has its own registry, ledger and warehouse. The SDK, routes and UI use that installation directly. There is no account switch in Ontology.

OpenAPI describes how to call the service. A versioned pipeline describes what each row represents, its key, fields and measures. The [shared Python SDK](../../modules/ontology/apps/sdk/application/README.md) handles the HTTP calls while each product chooses the resources it supports. Keep customer-specific source mappings in Ontology.

### One publication, two consumers

Suppose an Analytics dashboard shows failed checks by depot and a user asks Explorer how many have open work. Both need the same [`failures_by_site@1` definition](../../modules/ontology/apps/api/examples/inspections.yaml) and the same published run.

| Existing HTTP operation | When to use it |
| --- | --- |
| `GET /ontology/publications` | Discover successfully published datasets, keys, dimensions, measures, relationships, run IDs and snapshots for this installation. |
| `POST /ontology/publications/failures_by_site@1/query` | Request a projection or grouped aggregates. Pass the selected run ID and check for truncation. |
| `POST /ontology/publications/failures_by_site@1/batch` | Resolve several queries against one publication run. |
| `POST /ontology/publications/failures_by_site@1/extract` | Read a complete, bounded Arrow result at a selected run for local computations. |

In the [fleet example](../../modules/ontology/apps/api/tests/api/test_service.py), North has one failed inspection, two failed checks and one check with open work. Three open orders belong to that single check. Ontology counts it once. If the customer supplies no order source, the measure is unavailable (`null`). A known count of zero means no failed checks have open work.

### Product integration

- **Analytics** stores dashboard and report definitions, formulas, filters and settings. The [catalog adapter](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/catalog/ontology.py) discovers published versions at runtime. The picker, compiler and assistant read the same semantic definitions. Each open canvas pins a run per publication for chart and table requests. Supported aggregates run in Ontology. The existing SQL engine can use bounded, request-local inputs for more complex operations.
- **Explorer (AI Search)** offers a source picker and a ten-row preview. It remembers the last successfully previewed dataset and run for the application and owner. Opening Sources fetches the latest availability. Chat execution over Ontology data remains deferred. A future sandbox integration should fetch temporary inputs directly and keep uploads on the existing [persisted Arrow path](https://github.com/jakegill-harmonyai/product-catalog/blob/main/explorer/apps/api/src/services/analytics/explorer/dataset/service.py).

### Materialization and synchronization

**Materialization means computing a result and storing it for later reads.** Ontology already does this when a refresh publishes an Iceberg table. For example, `failures_by_site@1` calculates one row per site. When a user opens a dashboard, Ontology can read those rows without rerunning the joins between inspections, checks and orders.

| Operation | Example | What persists |
| --- | --- | --- |
| Query | Analytics requests failed checks by depot. | Analytics saves the chart definition and filters. Ontology retains the publication. |
| Extract | Explorer needs a set of rows for a Python calculation. | The sandbox uses temporary input. Explorer can keep the query and run ID to repeat the analysis. |
| Materialize | A dashboard repeatedly groups inspections by site and day. | Ontology could maintain a shared daily summary for both products if repeated computation proves costly. |

**Synchronization happens on the way into Ontology.** A product can expose committed transactions through a read-only view or export. Ontology can refresh from a complete snapshot, or eventually apply changes since a recorded source position. Consumers query the published result over HTTP. A request for the latest publication sees the last successful refresh, which can lag behind the source transaction.

The [storage and synchronization options](../research/ontology-communication.md#where-to-store-results) compare shared summaries, caches, temporary extracts and product-local replicas. They also explain when to refresh, how to handle corrections and what would justify changing the current design.

### Serving limits and performance

Both row endpoints cap results at 500 rows. A response with `truncated: true` cannot establish a complete total. Today the publication query applies field selection and equality filters to the current run. The run-specific endpoint only previews rows. Extend Ontology’s HTTP API for filtering and aggregation against a specified run and for larger bounded reads as needed. Keep Iceberg access inside Ontology.

Start with per-request HTTP. Measure dashboard latency, query volume and response sizes before changing the design. If a bottleneck appears, investigate batching and Ontology-owned indexes or summaries first. See the [communication research](../research/ontology-communication.md) for alternatives.

## One product, two customer mappings

Inspections reads a subject through an ontology interface and retains its stable reference as `subject_ref`. The reference must resolve unambiguously within the customer environment, even when two source systems reuse the same local ID. A display name can change without breaking inspection history.

An illustrative transactional schema is enough to support both customers.

```text
inspections        (id, template_id, subject_ref, status, completed_at)
inspection_results (id, inspection_id, question_id, value, passed)
```

| Inspections output | Manufacturer | Fleet operator |
| --- | --- | --- |
| Completed inspection | QualityInspection | VehicleInspection |
| Subject referenced by `subject_ref` | ProductionBatch | Vehicle |
| Individual result | QualityMeasurement | SafetyCheck |
| Failed result | Nonconformance linked to the batch | MaintenanceFinding linked to the vehicle |

The FDE maps the customer's batch or vehicle records to the input interface, then maps the published results back into the customer's ontology. A single result can feed several workflows. For example, a fleet operator can count safety failures in Analytics and open work orders for only the failures that meet its maintenance policy.

## Write-back and actions

**The application that owns a record decides whether a requested change is valid.** A mapping makes a committed fact available to other products. A separate action requests a new transaction from the responsible application.

1. Inspections commits a failed brake check for vehicle `V-42`. Its output identifies the inspection and the individual result.
2. Once the result lands in raw Iceberg, the fleet mapping creates a `MaintenanceFinding` linked to `V-42` and the source result.
3. A customer rule requests `CreateWorkOrder` for brake failures. Another customer may require a human review first.
4. Work Orders validates the request, applies its own business rules and commits the order. It returns the order ID and publishes the order status.
5. After the published order lands in Iceberg, the mapping layer links it to the original finding. Analytics and AI Search can now answer which failed checks still have open work orders.

The inspection remains valid if Work Orders is unavailable. Track the action as pending or failed and retry it independently. Give each intended action a stable idempotency key so a retry after a lost response can recover the same order. Preserve the source identity and originating action so importing the order status cannot trigger the same work again. Replaying a mapping has no operational side effects. An operator can request a separate action replay.

## What a product declares

| Area | What the product team specifies | What the FDE configures |
| --- | --- | --- |
| Discovery | Supported resource kinds and operations | Which published resources to share with this instance |
| `ApplicationRequirements` | Required and optional objects, properties, links and measures | Which shared resources satisfy the required meaning, units and freshness |
| Output | Published facts, stable record keys and the meaning of changes or deletions | How facts become objects and relationships |
| Actions | Supported operations, inputs, validation, authorization and retry behavior | Which workflows may request each operation and when approval is required |
| Presentation | Routes and views contributed to the shell | Navigation, labels and links into the customer workflow |

An FDE can change mappings and rules independently of the product release. When the application itself needs different behavior, the FDE can [fork it for that customer](vision.md#customer-forks-in-the-catalog). FDEs use their judgment to generalize recurring customer needs. Product and platform engineers own shared releases and evaluate upstream fixes for each fork.

## First proof and open decisions

The [service runbook](../../modules/ontology/README.md) demonstrates independent installations, subject navigation and reporting through FastAPI. The [implementation plan](../../modules/ontology/PLAN.md) tracks the remaining acceptance cases. Explorer chat execution over Ontology data and operational actions are still pending.

Verify each `PipelineDefinition` independently of its consumers, then use Analytics and AI Search as integration examples for Contracts. Keep dashboards, reports, conversations and uploaded files in their respective application stores.

1. Land two synthetic source schemas in raw Iceberg tables and map their retained snapshots to the same inspection and subject interfaces. Verify that the same product releases work with both mappings.
2. Reproduce a historical count by site after new records arrive. Then compare that count in Analytics and AI Search. Include one inspection with multiple failed checks to verify that both count inspections and can separately count failed results.
3. Demonstrate the write-back path with a completed inspection and a work order. Verify that a retry produces one order, a mapping rebuild produces no new orders and a status update resolves to the original finding.
4. Break a required subject relationship and surface the affected source record before enabling automation. Restore the mapping without changing either application.

The implementation still needs decisions on identity reconciliation, conflicting sources, source freshness, corrections and deletions, mapping version changes and action authorization. The automation runtime and SDK packaging remain deferred.
