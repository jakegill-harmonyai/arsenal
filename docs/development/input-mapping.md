# Mapping application inputs

Implemented 20 December 2026 · Registrar 0.1.2 and Ontology API and worker 0.3.15

A reusable dashboard should be able to ask for inspection counts by site wherever it is installed. The customer may call a site a plant and may publish several different counts. An FDE must be able to see the expected meaning, choose the publication, assign fields explicitly, check a sample and review the result before it takes effect.

## Delivery plan

1. Extend the existing [Contract](../architecture/ontology.md#contracts) with optional, versioned capabilities in `ApplicationRequirements` and a set of bindings. Keep resource choices, requirements and bindings in one revision. Upgrade existing installations without changing any selection.
2. Have Ontology evaluate a draft without writing it. For datasets check field types, nullability, key, grain and units. For object types check the interface and properties. For links check direction, both bound endpoint types and cardinality. Reuse these rules on save and on every application read.
3. Add **Inputs** beside **Resources** under **Registrar → Applications → Contract**. Import the application author's JSON, inspect each capability, choose a provided resource and map logical names manually. Show a preview, compatibility and the effect on readiness. Include binding changes in the existing review and discard workflow.
4. Expose ready inputs by logical name within the application's existing Ontology scope. Use the existing dataset query, batch and Arrow paths, and support object lookup and link traversal. Keep ordinary discovery available independently.
5. Exercise the factory dashboard and test a second vocabulary, missing inputs, incompatible measures, stale definitions, withdrawal, an unchanged resource-only Contract and isolation across applications.

## Decisions

- A capability owns its inputs. Its name and positive integer version give it a stable identity. A new version needs a fresh mapping. Authors ship a manifest alongside their application content. The FDE chooses a local resource on the **Resources** tab before binding it. Importing a manifest never grants a resource or picks a field.
- Unassigned required inputs can be saved as work in progress. Only ready capabilities expose mapped reads. An omitted optional input has no effect on readiness. A bad assignment must be fixed or removed before saving. A withdrawn or changed publication stops resolving on the next request.
- Bindings rename and project fields. Joins, conversions and derived values belong in Pipelines. Metadata can rule out an incompatible measure. The FDE remains responsible for confirming business meaning.
- Registrar handles registration and editing. Ontology owns validation, storage and resolution. Shipyard delivers the services. No new hub routes, SDK, Marketplace or identity work is needed.

## Verification

- [API tests](../../ontology/tests/api/test_inputs.py) exercise an upgraded ledger, projected datasets with renamed columns, snapshot pins, object properties and link direction across real Iceberg publications.
- The [browser workflow](../../tests/integration/verify-inputs.mjs) rejects a checks count assigned to an inspections measure. It then previews, saves and reloads a valid mapping, renders the five inspection visuals through Analytics and verifies withdrawal.
- Local Shipyard revision 58 reached ready and synced with all eleven workloads. The hosted preview returned the three factory sites. Both existing Contracts retained their selections and revisions. No dashboard or mapping was installed in the shared application.

## Acceptance walkthrough

Use the [factory example](../../examples/inputs) with Analytics. Provide `failures_by_site@1`, map the four dashboard fields, then save and read the mapped dataset from Analytics. A count of checks cannot satisfy the inspections measure even though both are integers. Withdrawing that binding should leave direct access to any independently provided datasets intact. A second application should see only its own choices.
