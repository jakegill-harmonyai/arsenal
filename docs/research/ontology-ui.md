# Ontology frontend case study and V1 requirements

**Current scope.** [Ontology and Pipelines](../../modules/ontology/apps/web/README.md) are read-only. Ontology covers object types, properties, link types and interfaces. Pipelines shows lineage and previews for all outputs, including [standalone datasets](../architecture/ontology.md#datasets-and-the-ontology) with their own columns and measures. The editing and customer selection workflows below are historical proposals.

**Original proposal.** Give forward-deployed engineers (FDEs) two views in the customer's environment. **Definitions** explains what an installed product requires. **Mappings** lets the FDE satisfy that requirement with local Iceberg data and verify the result. An engineer can move in either direction with the customer, contract version and selected field preserved.

Product engineers own the versioned definition and calculation. FDEs own the customer binding. For V1, assume the raw tables already exist and that product authors supply the business meaning of fields. The [metamodel](../architecture/ontology-metamodel.md) describes the wider vocabulary. The [inspection contract](../../modules/ontology/apps/api/examples/inspections.yaml) defines the first working scope.

## How the reference products handle the work

A fleet operator asks why yesterday’s failure belongs to North Depot when the vehicle is at South today. How does the FDE find the rule, explain the result and test a change?

### Palantir Foundry

[Ontology Manager](https://www.palantir.com/docs/foundry/ontology-manager/overview) lets a user search for an object type, inspect its properties and follow an edge in the link graph to the relationship and its backing sources. When a type implements an [interface](https://www.palantir.com/docs/foundry/interfaces/implement-interface), the author maps local properties to required interface properties and can leave optional ones unbound. Ontology Manager also handles required link and action constraints.

[Pipeline Builder](https://www.palantir.com/docs/foundry/pipeline-builder/navigation) shows the transformation graph alongside a preview. Selecting a node runs the upstream steps on a sample. Saving progress and deploying validated changes are separate actions. In Ontology Manager, authors can [review pending changes](https://www.palantir.com/docs/foundry/ontology-manager/save-changes) before saving.

**Design decision** — Start at the definition of `inspections.site`. State that it means the site responsible at completion. Link directly to the customer's rule, with the field already selected. Let the engineer inspect the assignment matched at that instant. The link should also work in reverse so the engineer can check the definition while editing.

### C3 AI Studio

In [Data Fusion's file integration walkthrough](https://docs.c3.ai/docs/platform/8.12/topic/df-file-source-connector-s3), selecting a transform on the canvas opens a choice of a field grid or custom code. The grid aligns source fields and types, expressions and target fields. The user can filter fields and preview both incoming records and transformed values. C3 documents an important limitation in this flow. A missing expression for a required field can survive preview and save, then fail during loading.

The [Object Model inspector](https://docs.c3.ai/docs/platform/8.12/topic/df-object-model-type-detail) opens from a list, grid or diagram. It shows field requirements, methods and relationships in both directions, including cardinality. A separate tab on the detail page shows records.

**Design decision** — Make a row for each expected field so omissions are visible. Keep an incomplete draft editable, mark missing required mappings immediately and require a complete check before publication. Show the same definition from search and from a mapping row. A searchable list can provide that access in V1.

### Tableau Prep

[Tableau Prep's join profile](https://help.tableau.com/current/prep/en-us/prep_combine.htm) puts the match conditions beside a summary of included and excluded values. Selecting a bar isolates the corresponding data for inspection.

**Design decision** — For a lookup that requires exactly one result, group inspections by zero, one or multiple matching assignments. Let the engineer open a failing group and compare the inspection key and completion time with candidate assignment intervals. Distinguish sample counts from a full check of pinned snapshots. A plausible preview can hide an overlap for another vehicle.

### Microsoft Fabric IQ

Microsoft's [ontology binding workflow, currently in preview](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-bind-data), assumes upstream preparation. On adding a source, an author can compare proposed properties with existing properties, including source columns and types.

**Design decision** — Let the FDE pick from registered sources and review each connection. A source column can supply an existing property. Adding a column to a customer's table must never silently add or redefine a product property.

## Proposed functional requirements

### 1. Definitions

An FDE should be able to answer “What counts as a failure, which site gets credit and what data do I still need?” before opening the editor.

- **Find a definition.** Search installed contracts, inputs, fields and outputs by name or stable ID. Show the exact version and the current customer's coverage. Filter to missing requirements or validation failures. A new installation must be browsable before any bindings exist.
- **Read its meaning.** Show the description, what one row represents, keys, field types, units when relevant, references and time basis. Distinguish an optional dataset from a nullable value. For a measure, explain which records qualify and what gets counted once. Mark missing descriptions as undocumented.
- **Follow a relationship.** Show the immediate neighbors of the selected item, including the direction and expected number of matches. For example, each check belongs to one inspection. Show known consumers and published outputs when declared. Use the same detail panel for objects and interfaces when the service supplies those definitions.
- **Trace a value.** Show the published source and rule alongside any draft change, with the last successful run and snapshot references. Open the exact rule in Mappings, or start a mapping for an unbound requirement. Keep definitions read-only.

### 2. Mappings

Open a binding within the current customer environment and contract version. Show its required and optional inputs, coverage, draft state and current publication. Selecting an input opens a grid with one row per target field. Keep unmapped rows visible from the start.

| Source | Rule | Required field |
| --- | --- | --- |
| `raw.inspections.id` | Direct, part of the primary key | `inspections.inspection_id` |
| `raw.inspections.finished_at` | Direct, timestamp with time zone | `inspections.completed_at` |
| `raw.depots.depot` | Match fleet and vehicle at completion | `inspections.site` |

- **Choose sources.** Search registered Iceberg tables, inspect columns and types, and request a bounded sample. Show table identity and snapshot. Make omission of an optional input explicit.
- **Edit a rule.** Highlight all source fields used by the selected target. Offer direct columns, exact lookups on one or more keys and lookups at an effective time. Require direct mapping of input keys. Let the FDE select the event time, interval start and interval end, and show the boundary rule in words. Provide searchable pickers for every operation.
- **Inspect a match.** Display the source row, candidate reference rows, chosen value and reason in one place. For a historical lookup, show the actual timestamps and time zone. Selecting an error opens the corresponding rule and affected records.
- **Keep work recoverable.** Save an incomplete draft and reopen it. Show changes from the published binding, grouped by input. Flag changes to the base revision or source schema and require a fresh check before running. Never overwrite a newer revision silently.

### Checks and publication inside Mappings

| Step | Evidence the FDE sees | Effect |
| --- | --- | --- |
| Check coverage | Required fields remaining, incompatible types, incomplete keys and invalid references to columns | Allow draft saves. Block a run on structural errors. |
| Preview | Sample size, snapshot IDs, source and mapped rows, and zero, one or multiple matches per lookup | Leave published data intact. Invalidate the sample when a relevant rule or source changes. |
| Review and run | Changed rules, warnings, optional inputs omitted, selected runtime and exact revision | On explicit **Run and publish**, check all rows on pinned snapshots, including non-null values, key uniqueness, references, lookup cardinality and output validity. |
| Inspect result | Run ID, time, runtime, input snapshots, check results, published output sample or actionable failure | Distinguish latest attempt from current successful result. Keep the last good output available on failure. |

A sample can expose a bad rule. Only a full run can establish coverage for its pinned inputs. If the run used newer snapshots than the preview, identify them. Show recent attempts and per-run details in a drawer on the mapping. A failed report binding should leave unrelated capabilities available.

## Acceptance case for the first release

Use the [seed records](../../modules/ontology/apps/api/examples/seed.py) and [expected results](../../modules/ontology/README.md) in two separate customer environments. Both use `failures_by_site@1`. The FDE should be able to reproduce both bindings through the UI without editing YAML, SQL or product code.

1. **[Fleet](../../modules/ontology/apps/api/examples/fleet.yaml).** Match `(fleet_id, vehicle)` using `finished_at`. An assignment includes its start and excludes its end. An empty end stays open. Inspection `a` resolves to North. Inspection `b`, at the exact transfer instant, resolves to South. North has one failed inspection, two failed checks and one check with open work despite three orders. South has one failed check and zero with open work.
2. **Break and repair the lookup.** Drop `fleet_id`. Vehicle 42 exists in two fleets. Show both candidate assignments for the affected inspection. In a separate test, introduce a gap in the assignment dates and show the unmatched row. Both errors must prevent publication, preserve the previous result and link to the offending rule.
3. **[Manufacturer](../../modules/ontology/apps/api/examples/manufacturer.yaml).** Map `raw.quality_log.plant` directly to the same site field. Omit orders. Mill has one failed inspection and one failed check. Show open work as **Unavailable**. A configured orders table that becomes unreadable must instead fail the run.

## Service dependencies and scope

The [runner](../../modules/ontology/apps/api/src/ontology/runner.py) already pins snapshots, validates data and records publications. Confirm these additional frontend needs against the service API before implementation.

- Read installed definitions, declared business meaning and consumers, source schemas and snapshot identities. The example contract gives types and keys. Explaining why three orders count once requires explicit measure documentation.
- Persist incomplete drafts separately from executable revisions, detect concurrent edits and retrieve the binding behind the published result.
- Preview an unpublished mapping on the server. Return structured errors with field paths, match counts and bounded examples. Reading rows from an existing run alone cannot explain an unfinished rule.
- List compatible runtimes, submit a revision, retrieve status and resolve the current published result. Keep storage credentials, execution and validation in the service.

Use the same navigation as [AI Search](https://github.com/jakegill-harmonyai/product-catalog/blob/main/explorer/apps/web/hosted/entry.tsx) and protect unsaved edits as [Analytics](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/web/hosted/entry.tsx) does. The mapping workflow should work independently of either product.

**Defer** definition authoring, a global graph editor, arbitrary transformations, source ingestion, scheduling, runtime provisioning, a standalone run console and permission management. Revisit a separate operations view when an operator needs to triage failures across many mappings.
