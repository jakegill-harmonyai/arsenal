# Ontology web

**Ontology** lists object types, their properties, link types and interfaces. Discover, resource search and the definition picker follow the same scope. Open an object type to inspect its **Properties** or follow **Relationships**. The graph keeps the declared direction when opened from either endpoint. A foreign key connects the reference field to the target key. A [pipeline-backed link](../../docs/links.md) connects the two object keys. Select its name to see the roles and columns for both directions.

**View lineage** opens the selected definition in **Pipelines**. The graph traces connected resources through raw Iceberg tables and transformations to an object type, link type or dataset. A static table without a sync starts at Iceberg. The graph uses the binding and run of the current publication. When a pipeline has never been published it shows the latest saved draft, or just the expected inputs if no draft exists. Dashed branches mark missing or omitted inputs, and inputs that only check references. Drag the canvas to pan. The zoom and **Fit graph** controls float in the lower right. The legend in the upper right counts the cards of each kind.

The cards between the raw tables and the output come from the plan that the worker executes.

- **Map** cards translate one source into a named input. A mapping with lookups shows one port per lookup.
- **Transform**, **join** and **aggregate** cards show typed steps in plain words. Consecutive row-by-row steps share a card when nothing else reads the rows between them.
- **Installed SQL** replaces the steps of a pipeline whose logic is a trusted SQL file. The API never returns that text.

Cards show the number of columns and, once a run has recorded them, the number of rows. A filter reads “121 of 1,440 rows”. Runs from before this feature show columns only.

Open [Ontology → Datasets](http://127.0.0.1:5391/ontology?section=Datasets) to browse published standalone outputs. Search by dataset name, column, measure description, unit or grain. The list excludes drafts and the backing tables of objects and links. Open [Production plan](http://127.0.0.1:5391/ontology?section=Datasets&dataset=production_plan%401) for a full-width preview. Use **View schema** for the published column and measure definitions or **View lineage** for the graph.

A dataset preview reads up to 500 rows from the published run. The footer says “First 500 rows” when there are more. Sorting applies to the preview. The link opens the current publication on reload. Returning to the list keeps the search. Links saved when Datasets was a Pipelines view still open.

The **Pipelines** picker groups outputs into **Object types**, **Link types** and **Datasets**. For a dataset, **View schema** shows columns, types, keys, nullability and any declared measures with their description, unit and grain. Closing the dialog keeps the current selection. An unpublished version is hidden once a later version of the same pipeline is published. A link to it still works. For an object or link, **View definition** returns to the corresponding definition in Ontology.

Selecting a card fades everything that neither feeds it nor depends on it, and opens **Data preview** below the graph. The panel lists the columns with their types and origins beside the rows. When a card holds several steps, choose one above the column list. Expanding the panel with nothing selected opens the output. Select the card again, click the canvas or press Escape in the graph to clear the selection. The footer counts the rows and columns in the displayed sample. Blank cells fill any remaining space and stay out of counts and selections. Sorting and resizing apply only to the displayed sample. A link with a selected node restores its table.

## Refresh status

The output node summarizes the [refresh policy](../../docs/refresh-planning.md). **Manual** means the service returned no policy for this pipeline. **Current** means the selected inputs match the published run. The age of the business events may still be unknown. **Ready** means a change can be processed when the worker next evaluates it.

Open **Run history** to compare the served run with work in progress. Follow the affected source to its delivery history or an upstream object to the pipeline that must publish first. Select **Refresh decisions** for earlier changes, scheduled slots, skipped evaluations, blockers and linked runs. A stopped run, cancelled run or retry can coexist with a successful publication. Selecting a run changes only the dialog.

## Source details

Select a raw table that a sync maintains, then **Source details**, to inspect the resource, raw destination, acquisition schedule and sync history. Last success measures delivery age even if the most recent attempt failed. A configured age limit applies to the selected pipeline. The matching delivery shows elapsed time from sync completion to publication. The panel marks the **Current raw table** and the exact sync **Used by this publication**. They can differ after a refresh. Filenames identify individual deliveries. The table keeps the same card across replacements. Links saved with an `origin:` node still open this panel.

**Pipelines → Connections** lists each connected system once, with the number of tables or upload resources it offers and the state of its latest syncs. Open a connection to see its **Syncs**: every table or resource, its raw table and its latest run, including those awaiting their first upload. Search either list by connection, resource, connector, raw table or latest filename. A resource with **No sync** needs an FDE to [register a sync](../../docs/connectors.md) before it can receive data.

Ontology and Pipelines are read-only. FDEs work in VS Code or their preferred editor and submit changes through the [backend API](../../docs/connectors.md), directly or through SDK and MCP tooling. A successful file delivery advances the raw snapshot. A failed delivery leaves the previous snapshot available. A separate pipeline run publishes new outputs.

## Registrar integration

[Registrar](../../../../docs/architecture/registrar.md) owns application registration and the editor for each instance's [Contract](../../../../docs/architecture/ontology.md#contracts). The editor uses the Ontology API to select published resources. Ontology validates and stores the selection. Matching `ApplicationRequirements` and enforcing runtime access remain deferred. This UI continues to show definitions and lineage. `PipelineDefinition` describes a pipeline in the generated client.

## Hosted application

Run `make workspace` from `modules/shell/` for [Ontology](http://127.0.0.1:5391/ontology) and [Pipelines](http://127.0.0.1:5391/ontology/pipelines). They use one [hosted entry](hosted/entry.tsx) and API. Run `make workspace-spoke` to serve both views from the [Shipyard deployment](../../../../deploy/ontology.md) using the same URLs. The standalone demo below uses its own warehouse and ledger.

## Local factory demo

From `modules/ontology/`, start the [connected factory](../api/examples/registry.erp.yaml) in a fresh Compose project. This creates a separate mock PostgreSQL ERP database, an Ontology ledger and an Iceberg warehouse. Use synthetic data in a trusted development environment because the API has no authentication.

```sh
export COMPOSE_PROJECT_NAME=ontology-sources ONTOLOGY_PORT=8012 ONTOLOGY_WEB_PORT=5183
export COMPOSE_FILE=compose.yaml:compose.web.yaml:compose.erp.yaml
docker compose build api web
docker compose up -d --wait --no-build
docker compose run --rm seed
```

Open [Failures by site](http://127.0.0.1:5183/pipelines?pipeline=failures_by_site%402) and select **Cells** or **Inspection results**. Five resources use a read-only PostgreSQL connection. Inspection results arrive as a CSV export through the backend upload API. The [seed](../api/examples/erp/connected.py) waits for all six raw snapshots before publishing the mappings. Running it again preserves existing ERP tables, committed deliveries and publications. The registry installs each pipeline as SQL (`@1`) and as [typed steps](../api/examples/typed/failures_by_site.yaml) (`@2`). A fresh project publishes `@2`. A project seeded earlier keeps `@1`.

[Connections](http://127.0.0.1:5183/pipelines?view=connections) → **Quality exports** also has an optional **Shifts** resource awaiting an Excel workbook with a sheet named `Shifts`. It has no downstream mapping. Its history stays empty until an FDE sends a workbook to the backend.

The [API documentation](http://127.0.0.1:8012/docs) runs on a separate port. The web container forwards `/api` calls to FastAPI. Run `docker compose down` with the same environment to stop this project and retain its volumes. Keep the connected project separate from existing static factory volumes. A sync needs its own destination.

| Source | Rows | Raw columns | Columns read per pipeline | Examples left in the ERP |
| --- | ---: | ---: | --- | --- |
| raw.erp_production_orders | 240 | 24 | 6 for Production plan | Routing revision, bill of materials, standard cost |
| raw.erp_lots | 240 | 21 | 2 for ProductionLot, 1 for Inspection | Supplier lot, heat number, serial range |
| raw.erp_inspections | 480 | 22 | 4 for Failures by site, 3 for Inspection, 2 for Inspected With | Sampling plan, inspector, recording time |
| raw.erp_results | 1,440 | 21 | 3 each for Failures by site, Gauge and Inspected With | Resolution, calibration due date, defect code |
| raw.erp_work_orders | 175 | 20 | 3 for Failures by site | Priority, labor estimates, completion time |
| raw.erp_cells | 5 | 20 | 5 for Failures by site | Cost center, shift capacity, maintenance group |

Select a raw table to see all its columns and up to 25 rows from the current Iceberg snapshot. The selected card and the grid use the same schema, including when the table is empty. Scroll horizontally to see more columns. A lookup table opens independently of any matches. For example, the seeded inspections table has 22 columns. The Failures by site transformation reads four of those columns to identify the inspection and find its plant at inspection time.

### Earlier static factory demos

The [static seed](../api/examples/erp/seed.py) remains available for installations using `examples/registry.yaml`. It writes directly to Iceberg and has no upstream sync history. To add columns to an original unmodified static warehouse, run the following once against that project.

```sh
docker compose exec api python -m examples.erp.seed --home /data --widen-existing
```

The command checks all existing factory tables against the synthetic rows before writing. A mismatch stops the upgrade. Each table gets its own Iceberg transaction and keeps its prior snapshots. Rerunning the command skips already widened tables. Existing publications stay pinned to their original inputs.

## Verify the mappings

Open **Production Lot → Relationships → Inspected With → View lineage**. Select the link output to preview the two columns of the 720 distinct lot and gauge pairs. The same link appears under **Pipelines → Link types**.

Open **Inspection** in Ontology. The subject link connects the inspection’s reference field to the key of **Production Lot**. Select the lot to see its incoming inspection link. Choose **View lineage** to see how the lot comes from the raw lots table. **View definition** returns to the lot.

1. In **Ontology**, choose **Datasets → Failures by site**. Open **View schema** to compare the inspection and check measures. Close it, choose **View lineage** and select the **Failures by site** output. The seeded output has 112 failed inspections, 121 failed checks and 92 failed checks with open work. Each failed check counts once even when several orders reference it.
2. Select **Map inspections**. The time lookup uses `division` and `cell_no`. Machining cell C01 moves from Cleveland to Toledo on February 1, 2026 at 08:00 UTC. Assembly cell C01 stays in Dayton. The start is inclusive and the end is exclusive.
3. Select a value in the first column of the transformation preview to inspect the source fields used by the binding and its lookup matches. Select **Cells** on the canvas to see all five seeded assignments and all 20 columns.
4. Select the output to inspect up to 50 rows of the published run. Step samples show up to 25 rows computed from the snapshots that run used. Source and mapping samples use current Iceberg snapshots. **Run history** lists the latest 25 runs. A decision can open an older run directly.

Previewing a transformation sends a mapping to `POST /ontology/bindings/preview`. This read-only operation returns a sample without saving a draft or queuing a run.

## Frontend development

Run from `modules/ontology/apps/web/` with Node 24 or later. The default API proxy targets port 8010. Set `ONTOLOGY_API` to use another local API.

```sh
npm ci
npm run generate:api
npm run verify
npm run build
ONTOLOGY_API=http://127.0.0.1:8012 npm run dev
```

The browser client is generated from the GET operations and the read-only transformation preview in [openapi.json](../api/openapi.json). Keep generated sources in sync with the OpenAPI schema. The frontend uses Vite, React, TanStack Query, React Flow, dagre for the graph layout, the existing products' shadcn components and Lucide. The UI reads definitions, bindings, samples, run history and publications through the service API.
