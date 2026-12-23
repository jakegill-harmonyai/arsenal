# How products can use a new ontology without a rebuild

**Discussion note.** A saved chart needs to know what “failed checks by site” means. The chart renderer needs to understand measures, dimensions and filters. The important choice is where the business names live.

## What the reference platforms do

| Consumer | Documented behavior |
| --- | --- |
| Foundry Workshop | [Supported widgets](https://www.palantir.com/docs/foundry/workshop/ontology-interfaces) can display and filter an object set through shared interface properties. A new implementing type can participate in that set without rebuilding the widget. |
| Foundry Marketplace and OSDK | [Installers map required inputs](https://www.palantir.com/docs/foundry/marketplace/install-product). Palantir [distinguishes Workshop references from compiled applications](https://www.palantir.com/docs/foundry/developer-console/marketplace-installation#handling-api-name-changes). Marketplace can remap Workshop resource IDs. It leaves API names embedded in [generated SDK](https://www.palantir.com/docs/foundry/ontology-sdk/overview) code unchanged. Palantir recommends an interface when concrete types vary across installations. |
| C3 AI | [Canonical source types](https://docs.c3.ai/docs/platform/8.12/topic/di-data-map-transform-source) isolate enterprise ingestion from the application model. A type that mixes in [FeatureEvaluatable](https://docs.c3.ai/docs/platform/8.12/topic/metrics-evaluating-metrics) can list available time series metrics and evaluate a named selection for specified objects and intervals. |
| Cube and dbt | [Cube](https://docs.cube.dev/reference/core-data-apis/rest-api) exposes model metadata through `/v1/meta` and accepts structured requests through `/v1/load`. [dbt’s Semantic Layer](https://docs.getdbt.com/docs/dbt-apis/sl-graphql#fetch-available-dimensions-for-metrics) lets a client request the dimensions available for selected metrics. |

## How that could work here

**General tools discover data.** Analytics and Explorer could use the same [publication catalog and query client](../../modules/ontology/apps/sdk/application/src/industrialize/ontology/sdk/client.py). A dashboard author selects a publication and measure, then picks a valid breakdown. Ontology should advertise supported combinations and validate every query. The [current metadata](../../modules/ontology/apps/sdk/application/src/industrialize/ontology/sdk/models.py) describes grain, unit and meaning, but lacks per-measure breakdown and aggregation rules. A total of distinct inspections across overlapping groups may require recomputation from detail.

**Business workflows declare requirements.** For [inspection capture](../architecture/ontology-metamodel.md#one-application-two-contracts), the proposed `ApplicationRequirements` specify a subject reference and label. In each instance's `Contract`, the FDE can bind that role to a production lot or vehicle implementing `Inspectable@1`. Explicitly select the allowed types for each role. Historical site reporting separately requires the responsible site at completion. Current site alone cannot satisfy it.

**Reusable dashboards ship as content.** An inspection dashboard can select measures from `failures_by_site@1`. Its [PipelineDefinition](../../modules/ontology/apps/api/examples/inspections.yaml) describes those measures. The [Analytics catalog adapter](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/catalog/ontology.py) discovers publications at runtime. The proposed [Contract](../architecture/ontology.md#contracts) will determine which publications Analytics can discover. Analytics owns the chart definitions and layout. [The spoke](../architecture/ontology.md#http-between-products-and-ontology) serves the data on demand.

**Test for reuse.** Keep the Analytics image and shared SDK fixed. Publish a new measure of scrap quantity by production line. An FDE should be able to build, save and reopen that chart using the regular editor. A new chart interaction or a new query operator can still require code. The [service plan](../../modules/ontology/PLAN.md#delivery-status) tracks the distinction between serving features and product integration.
