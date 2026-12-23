# Applying Contracts to Ontology reads

**Implemented in the workspace · 20 December 2026**

See the [workspace setup](../../modules/shell/README.md#analytics-and-ontology), [application read tests](../../modules/ontology/apps/api/tests/api/test_application_reads.py) and [browser workflow](../../tests/integration/verify-contracts.mjs). Each backend needs its own registration in Registrar. The isolated shell suite supplies test registrations automatically.

An FDE should be able to open **Registrar → Applications → Contract**, change which resources an application receives and see the result on the product's next read. The [first delivery](../architecture/registrar.md#first-delivery) saves those choices. This sprint connects them to Analytics and Explorer.

## Workflow

1. Register Analytics and Explorer as separate installations. In **Overview**, copy the stable application ID for each backend. Configure it once per instance.
2. In each **Contract**, provide `failures_by_site@1`. Provide `production_plan@1` to Analytics and exclude it from Explorer. Preview the data, review the changes and save.
3. Open the Analytics dataset picker. Both datasets should appear. Select *Production plan* and render a chart. Open Explorer's source picker and preview *Failures by site*. It should be the only dataset offered there.
4. Add *Production plan* to Explorer. Refresh its picker and preview the same published run as Analytics. Withdraw the dataset and retry the preview. Explorer should report that the saved source is unavailable. The Analytics chart should still work.

The [case study](../research/ontology-contract-consumption.md) motivates two choices. Apply selections in Ontology so all products see consistent results. Test an already running client with a saved resource ID so a picker change alone cannot pass the test.

## Baseline before implementation

Read-only checks through the shell on port 5391 on 20 December 2026 gave these results. They describe the development installation at the time of review.

| Request under `/products/` | Observed result |
| --- | --- |
| `registrar/api/registrar/applications` and `registrar/api/registrar/contracts` | Zero registrations and zero Contracts |
| `registrar/api/registrar/resources` | Two datasets, three object types and two links |
| `ontology/api/ontology/publications` and `analytics/api/analytics/catalog/schemas` | Ontology returns six publications. Analytics lists all six as tables. |

The [Contract editor inventory](../../modules/ontology/apps/api/src/services/ontology/contract/service.py) offers `failures_by_site@1` and `production_plan@1` as datasets. It represents the remaining outputs through `ProductionLot`, `Inspection`, `Gauge`, `Inspection.subject` and `InspectedWith`. The [Analytics adapter](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/catalog/ontology.py) previously listed `subjects@1`, `observations@1`, `gauges@1` and `lot_gauges@1` as independently queryable tables. The [publication and run routes](../../modules/ontology/apps/api/src/routes/ontology/router.py) currently operate across the installation.

[Explorer](https://github.com/jakegill-harmonyai/product-catalog/blob/main/explorer/README.md#ontology-service) has a service URL and client dependency. Its source picker reads publications independently of chat. [Registrar preview](../../modules/registrar/apps/api/src/services/ontology.py) reads from the full inventory, including backing pipelines. Verify the saved selection from the product itself.

## How a backend selects its Contract

Registrar owns registrations. Ontology stores the [Contract](../architecture/ontology.md#contracts) under the installation and application UUID. The product owns its dashboards, filters and source choices. Shipyard delivers workloads and the shell provides navigation. Neither needs a new application configuration route.

Bind the existing Ontology service and pass the UUID from **Overview** as the `application-id` setting. The backend receives both values through its [installation bindings](https://github.com/jakegill-harmonyai/product-catalog/blob/main/README.md#install-the-data-applications). Installation names, releases and product names may change. A fork gets a new UUID and starts with no selections.

```text
ONTOLOGY_URL=http://ontology-api:8000
ONTOLOGY_APPLICATION_ID=<registration UUID>
```

Each backend builds the [existing client's](../../modules/ontology/apps/sdk/application/src/industrialize/ontology/sdk/client.py) base URL as `{ONTOLOGY_URL}/applications/{application_id}`. The client already appends `/ontology`. This keeps the client generic and lets two instances of the same image use different Contracts. The browser continues to call its product API.

```text
GET  /applications/{application_id}/ontology/publications
POST /applications/{application_id}/ontology/publications/production_plan@1/query
```

These [Ontology routes](../../modules/ontology/apps/api/src/routes/ontology/applications.py) serve the application. The UUID selects the Contract locally, without a registration lookup on each request. Registrar and the Ontology authoring UI retain their existing installation-wide routes for resource discovery and previews. Changing a saved selection requires no backend restart, pipeline refresh or Shipyard revision.

## Implementation steps

### 1. Serve datasets through the Contract

Add a read router to [Ontology](../../modules/ontology/apps/api/src/main.py) and publish its OpenAPI schema. Reuse the [editor's resource classification](../../modules/ontology/apps/api/src/services/ontology/contract/service.py) and [publication readers](../../modules/ontology/apps/api/src/services/ontology/publication/service.py). Keep the application routes limited to product reads. Give the handlers distinct operation names.

Read the latest saved revision once per request. Intersect the provided resources with available publications before opening any Iceberg data. Use a set-based lookup and keep one run per batch. No calls to Registrar or the hub belong on this path.

| Situation | Product behavior |
| --- | --- |
| Backend lacks a valid application ID | Show that the Ontology connection needs configuration. Keep unrelated product features available. Never fall back to the installation-wide catalog. |
| No saved Contract, an empty selection or all resources excluded | Return an empty list. Registrar retains the distinction between these states. |
| Dataset selected | Return its fields, keys, measures and run metadata. Omit references to unavailable targets. Keep object and link backing tables out of the dataset list. |
| Direct query, batch or Arrow extract | Check the exact pipeline version on each call. For a pinned read, require a successful refresh of that version in this installation. Never silently substitute another run. |
| Unknown, excluded, withdrawn or unavailable resource | Omit it from discovery. Return 404 for direct reads, including saved run IDs. Preserve saved chart and source references for repair. |
| Contract storage unavailable | Return 503 and show a retryable error. Preserve the last saved choices. |

Current reads pick up a refresh of the same definition. Pinned reads continue to use their recorded run. A new pipeline version requires a new selection. A committed change applies to the next request. In-flight requests can finish. Avoid caching selections across requests. Verify database query counts and latency against the existing catalog with both small and large selections. Confirm the query count stays constant as the number of selected resources grows.

### 2. Connect Analytics to the installed workspace

Show a copyable `ONTOLOGY_APPLICATION_ID` setting in Registrar's existing **Overview**. Use the same [Shipyard workflow](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md#workspace) on every spoke. Supply the two IDs independently in the installation selections. Preserve each instance's configuration across restarts. Keep customer values out of source control.

Configure the [Analytics adapter](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/catalog/service.py) once for all Ontology reads. Verify the picker, assistant catalog, chart queries, exports and saved run IDs. Keep local semantic tables independent. Review saved content that uses backing tables.

For [the isolated workspace test](../../modules/shell/Makefile), seed ERP publications, register the two apps through Registrar, save the example Contracts and supply the returned IDs to the product backends. Reuse those registrations in [Registrar test](../../tests/integration/verify-registrar.mjs) to avoid a duplicate installation. Leave registration and selection manual in the shared workspace.

### 3. Connect Explorer

Add an Ontology source picker and a bounded row preview through Explorer's own API. Use the same discovery and query operations as Analytics. Keep the selected dataset and run reference in Explorer. Load previews on demand and show when the preview is truncated. Show unavailable sources and allow reselection. Keep uploads separate. Chat execution, model calls and storing copies of Ontology rows are outside this delivery.

### 4. Cover object and link reads

Use the same application route prefix for object types, object reads, link types, relationships and paginated traversal. Require the selected object type for a direct read. A link needs its own selection and both endpoint types. Recheck these on every page and in both directions.

Test the foreign key `Inspection.subject` and the join table behind `InspectedWith`. When a relationship is withheld, omit both the relationship and its [backing reference](../../modules/ontology/apps/api/examples/observations.yaml) from the [object response](../../modules/ontology/apps/api/src/services/ontology/publication/service.py). Verify that selecting an object alone never adds its underlying dataset to Analytics.

The [saved selection](../../modules/ontology/apps/api/src/schemas/ontology/contract.py) records kind, name and provision status. A reused name can point at a different definition. Store a fingerprint of the exposed schema and link endpoints with each provided resource. Flag changed definitions for review in Registrar and omit them from product reads until confirmed. Exclude run IDs and row refreshes from the comparison. Review older selections that lack a definition reference.

## Completion checks

- Run the opening workflow in both products. Repeat via raw HTTP using a remembered ID, a pinned run, a batch and an extract. Verify availability changes on the next request without restarting either client.
- Repeat with two instances of the same product. Rename one, update its release metadata and register a fork. Check the original selections survive and the fork sees no resources.
- Exercise a stale Contract save, a removed link between pages, a fresh publication version and a saved chart whose source is withdrawn and restored. Verify unrelated applications remain unchanged.
- Stop Registrar during an isolated read test. Confirm the products can still query Ontology. Check that a Contract lookup failure is distinguishable from a valid empty result.

## Deferred

[Input mapping](input-mapping.md) follows this delivery and adds versioned capabilities to the existing Contract. Authentication, user identity, service identity, SDK tooling, Marketplace and operational application deployment remain deferred.
