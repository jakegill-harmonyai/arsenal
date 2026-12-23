# Ontology metamodel

**Working proposal.** A forward-deployed engineer (FDE) should be able to install the same Inspections release for a manufacturer and a fleet operator by configuring local types, mappings and bindings. A customer can introduce a new kind of subject without changing the platform vocabulary, rebuilding Inspections or writing a database migration.

The [ontology overview](ontology.md) describes how products contribute and consume data. This document proposes the definitions needed to make those promises testable. The [glossary](https://github.com/jakegill-harmonyai/shipyard/blob/main/GLOSSARY.md) defines the terms. The examples are design sketches. They do not define a released configuration format.

## The first design decision

**Declare only the requirements a capability needs for trustworthy results.** Inspections needs a stable reference and a label to select a subject. A report grouped by responsible site needs to know which site was responsible when the inspection finished. An automation that opens a work order needs an authorized operation and a way to identify the triggering result.

A customer with only today's depot assignment can still record inspections. Their data cannot support a historical site breakdown for last month. The platform should explain which requirement failed and keep unrelated capabilities available.

| Who | Owns | Example change |
| --- | --- | --- |
| Platform engineer | Metamodel and interpretation rules | Add support for effective-dated relationships |
| Product engineer | Versioned `ApplicationRequirements` and reusable definitions | Publish a measure for failed inspections by site |
| Customer, through the FDE | Local types, relationships, pipelines, mappings, bindings and workflow rules | Bind the subject to a vehicle and resolve its depot at completion |
| Ontology service in the spoke | Validation, revision history and physical read structures | Check a link target and index inspection history |

An FDE can define a local type using existing concepts. A new primitive, such as a new kind of temporal relationship, requires a platform change. A customer-specific workflow can still use a [product fork](vision.md#customer-forks-in-the-catalog).

## Platform-managed ontology

**The customer's spoke is the source of truth for its ontology.** An FDE should be able to connect from a fresh workstation, discover the complete model and propose a change. The spoke keeps the history and supports recovery without a Git checkout, a product build or a Shipyard deployment.

### How an FDE changes the model

1. **Discover.** Read the active revision through the Ontology API. Inspect types, properties, interfaces, relationships, pipeline outputs and the mappings between them.
2. **Propose.** From the editor, save a change set in the spoke against that revision. For example, define `ProductionLot` as an `Inspectable@1` before the ERP is connected. Later bind its properties to a pipeline output.
3. **Review.** Ask the spoke to validate references and return a diff, including affected pipelines and application Contracts. Resolve incompatible changes before activation. A type can exist while its data is unavailable.
4. **Activate.** The spoke records the reviewed selection and advances the active revision in one transaction. If someone else has changed the base, fetch the intervening changes and review the revised proposal. A failed activation leaves the previous revision intact.
5. **Recover.** Inspect earlier revisions and their authors. To roll back, revalidate the earlier selection and activate it as a new revision. Refreshing or restoring records is a separate operation.

Ontology and Pipelines stay read-only in the UI. [Registrar](registrar.md) edits each application instance's [Contract](ontology.md#contracts) separately. An ontology change must never silently grant an application access to another resource.

### Ontology as code

| Use of code | Role in this design |
| --- | --- |
| Manage a customer's ontology | The planned management SDK and MCP tools call the same API from the FDE's editor. The spoke retains drafts and revision history after the editor closes. |
| Consume a customer's ontology | The [existing Python client](../../modules/ontology/apps/sdk/application/README.md) reads published data. Future generated types can reflect the definitions available to an application. Regenerating client code leaves the ontology unchanged. |
| Distribute reusable definitions | A product team could version interfaces, templates or example definitions in Git. Importing them would propose a local change. Updating the package would leave existing installations unchanged until reviewed. |

For example, a Python class named `ProductionLot` could describe an object returned by the API. The class can be regenerated from the spoke. Editing that class has no effect on the installed type.

### Service responsibilities

The metadata operations of the Ontology API and its PostgreSQL catalog together serve the role of [Foundry’s Ontology Metadata Service](../research/foundry-ontology-as-code.md#how-this-maps-to-our-spoke). The same API also exposes object lookup, link traversal and dataset queries. DuckDB and Spark are [execution engines](../research/ontology-runtime.md). Switching a compatible pipeline between them should leave the ontology definition and application query unchanged.

**Today.** The [management API](../../modules/ontology/docs/ontology-management.md) stores immutable [relational revisions](../../modules/ontology/apps/api/src/models/ontology/management.py) in PostgreSQL. On first startup it imports legacy type and link declarations. The API and worker still load the [trusted operator inventory](../../modules/ontology/apps/api/src/lib/installation.py) for approved tables, connections, pipeline files and runtimes. Each [binding](../../modules/ontology/apps/api/src/services/ontology/binding/service.py) captures its pipeline definition and source mapping. A new run records both its binding and its ontology revision.

For example, [the factory](../../modules/ontology/apps/api/examples/registry.spoke.yaml) and [the fleet](../../modules/ontology/apps/api/examples/registry.fleet.yaml) both use [`subjects@1`](../../modules/ontology/apps/api/examples/subjects.yaml). Its output has `ref` and `label` and implements `Inspectable@1`. The installed revision records whether `Inspection.subject` points to `ProductionLot` or `Vehicle`. Changing that target requires reviewing a proposal in the spoke.

### Canonical representation

The [case study across three installations](../research/ontology-definition.md) separates the logical model, its storage and the format clients exchange.

| Layer | Representation |
| --- | --- |
| Installed model | Versioned relational records in PostgreSQL for interfaces, types, properties, links and their stable IDs. A revision pins the exact members and separately versioned pipeline bindings. |
| API and export | Versioned JSON represents a change set or a snapshot. JSON Schema checks structure. The service resolves references, compatibility and effects on existing consumers. |
| Business records | Runs pin inputs and the applicable revision. Iceberg snapshots identify the records. A refresh can change the records under an unchanged model. |

The [metadata experiment](../research/ontology-definition.md#what-the-case-study-verified) reconstructed all three examples from JSON. The [management tests](../../modules/ontology/apps/api/tests/api/test_management.py) recover all three models after restarting without the original type and link declarations. See the [HTTP example](../../modules/ontology/README.md#manage-the-ontology) for the current workflow. Management SDK syntax remains open.

## What the metamodel must express

The metamodel describes the kinds of definitions a customer can make and the rules for combining them. For example, **object type** is part of the metamodel, **Vehicle** is a type in one customer's ontology and **V-42** is an object. Adding a type changes customer metadata. Recording a new vehicle changes business data.

Every published definition has a stable identifier, an owner and a version. A display label can change independently. Each `Contract` references the selected resources by identifier. A customer revision pins the exact definitions and bindings used together.

| Definition | Required meaning | Rule to validate |
| --- | --- | --- |
| **Capability** | A part of a product or workflow with its own required inputs, operations and published outputs | Validate and enable it independently. Include the requirements of any capabilities it depends on. |
| **Interface** | Guarantees a consumer requires, including properties, relationships or actions | Every bound type satisfies all required members. Optional members can be absent. |
| **Object type** | A concrete business category, its key, properties, relationships and implemented interfaces | A local type can implement several interfaces. Its key must identify one object within its declared scope. |
| **Property** | Owning object type, stable field ID, value type, meaning, nullability and unit where applicable | An optional field may be absent. A nullable field may be present with an unknown value. Neither implies zero. |
| **Relationship** | Named source and target, allowed count in each direction and time basis | A required single target resolves exactly once at the requested instant. A many-valued path cannot silently multiply a measure. |
| **Source** | A customer dataset or a product's published output, its owner, record key, freshness and correction or deletion semantics | Each input row is traceable to a source and record key. Private application tables stay outside the catalog. |
| **Mapping** | How source records supply identities, properties and links | Field selection, conversion, key lookup and time-based lookup must produce values satisfying the target definition. |
| **Binding** | Which local types, mappings or actions fulfill a named requirement of an installed capability | Resolve every required reference within the customer environment. Make the allowed subject types explicit. |
| **[Dataset](ontology.md#datasets-and-the-ontology)** | A tabular result, its grain, key, columns and any measures | A dataset can serve several applications. Only an explicit object or link registration adds a type to the ontology. |
| **Measure** | The dataset column, calculation, grain, which observations qualify, time basis, valid breakdowns and how partial results combine | Each observation contributes according to the declared grain. Reject unsupported groupings. |
| **Action** | A requested change, its owner, typed inputs and result, authorization and retry semantics | Only the owner commits a change. A retry of one intended action must have the same effect as one request. |

An application can declare named inputs for each capability in `ApplicationRequirements`. The FDE satisfies those inputs in a [Contract](ontology.md#contracts) for one instance. The same interface can serve in several roles. For example, the bindings for the vehicle being inspected and the vehicle that towed it may select different sets of vehicles. A mapping explains how to identify a vehicle from a source row. A binding selects where that mapping applies.

A binding satisfies a requirement when the selected type guarantees every required member with compatible meaning, type, units, nullability and cardinality. The source must meet the consumer's freshness requirement. A type may offer extra properties. A nullable label cannot satisfy a required non-null label until the mapping provides a reliable value. Check both the declarations and the records they describe.

For the first version, support direct field selection, explicit unit conversion, exact key lookup and lookup at an effective time. More complex transformations can run in a source adapter that publishes a new source. This keeps the mapping rules small enough to validate and plan before a query runs.

## One application, two Contracts

The Inspections team publishes `ApplicationRequirements` once. Each customer has a separate `Contract` for its installation. In these examples, required fields are non-null unless explicitly marked nullable. Each completed inspection has one subject. Each result belongs to one inspection. A result has its own identity so the same question can be answered more than once.

```yaml
interface: Inspectable@1
required:
  ref: object_reference
  label: text

capability: inspections.capture@1
requires:
  subject: Inspectable@1
publishes:
  completed_inspections:
    key: [inspection_id]
    fields: {inspection_id: id, subject_ref: subject.ref, completed_at: instant}
  results:
    key: [result_id]
    fields: {result_id: id, inspection_id: id, question_id: id, passed: boolean}
    parent: {output: completed_inspections, via: inspection_id, matches: exactly_one}
```

Only the first row below belongs to Inspections. Other products or local workflows can consume its published facts without adding dependencies to capture.

| Capability | Requires | Provides |
| --- | --- | --- |
| `inspections.capture@1` | A subject that implements `Inspectable@1` | Completed inspections and their finalized results |
| `reporting.failures_by_site@1` | Both capture outputs and exactly one responsible site per inspection at completion | Failed inspection and failed check counts by site |
| `reporting.open_work@1` | Failed results, explicit result-to-order links and current order state | Failed checks with open work |
| `maintenance.follow_up@1` | A qualifying result, a customer rule and an authorized `CreateWorkOrder` action | A request with a stable identity and the resulting order reference on success |

The source names below identify logical datasets. Each mapping run resolves those names to raw Iceberg table snapshots. Storage endpoints, credentials and executor-specific SQL belong to deployment configuration and platform code.

The two customers bind the same capture and site reporting requirements. Each source key identifies a subject within its source. The platform resolves that key to a durable object reference. The reporting binding resolves the site independently.

```yaml
customer: manufacturer
inspections.capture@1.subject:
  type: ProductionBatch
  implements: Inspectable@1
  source: production.batches
  key: [plant_id, lot_number]
  label: lot_label
reporting.failures_by_site@1.site_at_completion:
  source: production.inspection_log
  via: completed_inspections
  match: [inspection_id]
  value: plant_at_inspection
```

```yaml
customer: fleet
inspections.capture@1.subject:
  type: Vehicle
  implements: Inspectable@1
  source: fleet.vehicles
  key: [fleet_id, vehicle_id]
  label: fleet_number
reporting.failures_by_site@1.site_at_completion:
  source: fleet.depot_assignments
  via: completed_inspections.subject_ref
  match: [fleet_id, vehicle_id]
  value: depot_id
  at: completed_inspections.completed_at
  valid_from: assigned_at
  valid_until: released_at
```

The manufacturer supplies a historical observation keyed by inspection. The fleet derives the site through the inspection's subject and its assignment history. In both cases the value must resolve to one site reference. The FDE must confirm that the site was responsible at completion. Physical inspection location would be a separate relationship. A roadside inspection can happen far from the responsible depot.

### Identity and time

- Resolve a source record using the customer environment, source, object type and complete source key. A batch and a vehicle can both have the local number `42`. An explicit identity mapping can associate two source records with the same object.
- Use one authoritative mapping per property or relationship within a binding. Conflicting values require explicit resolution by the FDE.
- Keep references stable through renames and approved source migrations. If a source reuses an identifier, require a discriminator or a reviewed reconciliation before linking historical records.
- Evaluate assignments over `[assigned_at, released_at)`. An absent end means the assignment is still active. At a handoff instant the new assignment applies. A gap produces zero matches. An overlap can produce more than one.
- Preserve event time separately from when a record reached the ontology. Resolve the site at completion and retain its provenance. A subsequent transfer leaves the old inspection at its original site. A correction to historical assignments can require recomputing affected observations.

## Query rules

The platform can expose many relationships for navigation. A measure specifies which paths are safe to use for aggregation. For the first proof, use completed inspections with finalized results. Count only explicit failures. A missing or pending outcome cannot establish a pass.

| Measure | One observation | Qualifying condition | Valid aggregation |
| --- | --- | --- | --- |
| Failed inspections | Inspection | At least one result failed | Count qualifying inspections once |
| Failed checks | Result | The result failed | Count qualifying results |
| Failed checks with open work | Result | The result failed and at least one linked order is currently open | Count qualifying results once, independent of the number of open orders |

Time breakdowns use the inspection's completion time. Site breakdowns additionally require the historical site binding. Declare the reporting time zone before deriving a calendar day. The third measure additionally depends on the latest available order state. Show its freshness. When no order data is bound, report that measure as unavailable. A zero would assert that the orders were checked.

For a breakdown by failed question, a single inspection can belong to several groups. Count distinct inspection IDs within each group and recompute the overall total. Daily totals by site can be added when every inspection belongs to one day and one site.

### What gets prepared in the spoke

Resolve the bindings at activation. Store definitions as versioned metadata. The [mapping runtime](../research/ontology-runtime.md) reads retained Iceberg snapshots and publishes typed relations with explicit keys and approved measure definitions. Products [query Ontology on demand](ontology.md#http-between-products-and-ontology). If measurements justify indexed serving tables, Ontology owns and maintains them centrally within the spoke. Keep details for drill-down. The following are candidate physical structures for the [measured workloads](../research/ontology-case-study.md#local-postgresql-experiment).

| Read | Candidate structure |
| --- | --- |
| Recent inspections of a subject | One row per inspection, indexed by subject reference, completion time and inspection ID |
| Counts by site and day | Inspection rows with a resolved site and failed result count, with a daily summary when justified by query volume |
| Checks with open work | One row per result plus a result-to-order relation, queried with an existence test |

The product teams own the definitions of observations and measures. The platform can change storage, indexes and summaries while preserving their meaning. A customer-specific inspection question adds result records. It requires no new platform column. If a property becomes a frequent filter, the platform can give it a typed column or index.

## Activation and change

Validate each capability against the proposed revision before exposing it. Check definitions first, then actual keys, reference coverage, units, cardinality, historical intervals and freshness. Check representative business examples with the FDE. Data types alone cannot prove that two fields mean the same thing.

Report failures with the capability, violated rule, affected source keys and suggested correction. Keep those details in the spoke. For example, a fleet inspection matching two depot assignments at completion should identify both assignments. Silently choosing one would make the historical report unreliable.

For a failed upgrade, retain the last valid revision. At first installation, enable only capabilities with satisfied requirements. Continue checking incoming records after activation. If later records violate a guarantee, mark the affected report incomplete, show its coverage and freshness, and withhold dependent actions until resolution. Mapping rebuilds cannot trigger operational writes.

For example, the fleet can bind `maintenance.follow_up@1` to an action owned by Work Orders. The rule supplies the vehicle reference and the failing result ID. The runtime assigns a request ID to the intended order and reuses it on retries. Work Orders validates the request and publishes the new order and its link to the result. A fleet can also report on orders created manually without enabling the automation.

| Change | Expected handling |
| --- | --- |
| Rename a source column | Update the mapping and revalidate. Saved reports retain their field IDs. |
| Add a trailer as another inspectable type | Declare or reuse a local type, map its keys and opt it into the subject binding. |
| Change a measure from counting failed checks to counting inspections | Publish a distinct measure ID. Existing reports retain their original meaning. |
| Require a formerly optional relationship | Version the `ApplicationRequirements` and validate each affected `Contract` before adopting that version. |
| Retry a failed work request | Reuse the original request identity. A separate intended order receives a separate identity. |

## Acceptance cases

| Scenario | Expected result |
| --- | --- |
| Batch and vehicle share local ID `42` | Distinct references, with no cross-link |
| Vehicle moves from North to South after inspection | Historical count stays at North |
| Inspection occurs exactly when assignments change | Exactly one match at South |
| Missing or overlapping assignment | Historical site requirement fails with the affected keys. Capture remains usable. |
| Two failed checks, three open orders all for the first check | One failed inspection, two failed checks and one failed check with open work |
| Final linked order closes | The open-work count falls to zero after refresh. Both historical counts are unchanged. |
| New source records arrive after a run | Replaying its retained snapshots and mapping revision reproduces the original counts |
| A required snapshot has expired | Fail the replay and identify the missing input. Never substitute current data. |
| Mapping is rebuilt twice | Identical facts and no additional order requests |

## First implementation boundary

Validate both customer configurations and the acceptance cases with a standalone mapping run. The `PipelineDefinition` must produce the same results regardless of the consumer, storage provider or supported executor. Keep executable query construction in trusted platform or product code.

Analytics and AI Search will consume these versioned definitions and query the published data through the Ontology HTTP API. Preserve their private databases and separate upload permissions. The [service implementation plan](../../modules/ontology/PLAN.md) tracks the working FastAPI and worker paths and the remaining metamodel requirements. The management SDK will build on the revision API. Generated application clients and the automation engine remain deferred.
