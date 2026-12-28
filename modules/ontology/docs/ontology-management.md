# Platform-managed ontology and management API

## Goal

An FDE connects to an installed spoke from a clean workstation and discovers what an inspection means there. They add a type, review the effect on existing applications, activate the change, and hand the work to another engineer. Everything needed to resume a proposal or recover an earlier model lives in the spoke.

The [metamodel](../../../docs/architecture/ontology-metamodel.md#platform-managed-ontology) and [storage decision](../../../docs/research/ontology-definition.md#relational-storage-and-activation) establish ownership. The first implementation covers the PostgreSQL model, HTTP management operations, and their use by existing readers and workers. The API is the interface for future management SDK and MCP clients. Ontology and Pipelines stay read-only. Registrar retains its separate Contract editor. Defer repository-driven Ontology as Code and generated application clients. The [population guide](ontology-population.md) covers pipeline authoring, output mappings, publication and source registration.

## Implementation status

The [HTTP example](../README.md#manage-the-ontology) and [integration tests](../apps/api/tests/api/test_management.py) exercise the first implementation. Each revision has a complete relational snapshot. The design favors simple historical reads over deduplicating unchanged members. The API checks the active pointer on each serving request and reuses the last compiled view until the revision changes.

The current model supports any number of [versioned interfaces per object type](#give-a-type-several-interfaces), explicit property declarations, primitive scalar kinds and [versioned Value Types](value-types.md). Interface roles name one required target interface. A string mapping requires an exact match to the installed object pipeline's properties, and the type must include that pipeline's interface. An explicit mapping assigns every logical property to a compatible output column and selects a binding. The foreign-key link ID is `SourceType.role`. A pair output supplies a named many-to-many link. Custom string keys and titles map to `ref` and `label` on object reads. A [reviewed changeover](ontology-population.md#change-a-live-mapping) carries compatible application selections and refresh policies forward in the activation transaction.

## Give a type several interfaces

`implements` takes one interface or a list. One interface reads back as a string and several as a list. The API also returns `interfaces`, which is always a list, on object types, Contract resources and object reads. The older `interface` field holds the first entry.

```json
{"objects": {"ProductionLot": {
  "implements": ["Inspectable@1", "Shippable@1"],
  "properties": {"ref": {"type": "string"}, "label": {"type": "string"}, "ship_to": {"type": "string"}}
}}}
```

The type must satisfy every interface it lists. Properties match by name, so two interfaces that give one name different types cannot share an object type. An application input or a link target accepts the type if any of its interfaces matches.

**Adding an interface to a type in use is safe.** Saved Contracts, publications and refresh policies stay as they are. The type must already have the properties that the new interface requires, because adding properties to a type that an application uses is still refused.

**Removing an interface is refused while an application uses the type.** To move applications from `Inspectable@1` to `Inspectable@2`, list both versions, move each application in Registrar, and leave the old version in place. Listing the same interfaces in a different order is not a change.

A pipeline still declares a single `interface`. Declare any others on the object type through a management change. An installation seed cannot declare them.

Rebuild management clients before adding the first second interface. A client from before this change reads `implements` as a string and rejects a list.

## What changes and what stays separate

| Concern | Owner and lifecycle |
| --- | --- |
| Value Types | The spoke owns immutable definitions, constraints, quantity kinds and unit codes. Interfaces and objects refer to a specific version. |
| Interfaces | Versioned guarantees such as `Inspectable@1`. A changed guarantee needs a new version. |
| Object types | The spoke declares identity, title, typed properties and interface membership. A type can exist before any source is connected. |
| Link types | One definition records both endpoints, role names and cardinality. A reference column or a dedicated pair output can supply a link. |
| Output mappings | A revision selects the pipeline version and, for explicit mappings, the binding and field assignments. Standalone reports remain datasets. |
| Source mappings | The existing binding API selects ERP fields and lookup rules. A run pins its immutable binding and input snapshots as well as its ontology revision. |
| Application Contracts | Each application selects its own resources. The management API reports dependencies and blocks changes that would reinterpret a selected resource. It never rewrites a Contract. |
| Operations | The operator approves infrastructure and optional legacy pipelines. Engineers register resources and author typed pipelines by HTTP. Credentials and executable SQL stay outside metadata requests. Shipyard delivers software independently. |

For example, the same `observations@1` output has `subject_ref` in all three fixtures. The factory resolves it to ProductionLot, the fleet to Vehicle, and the manufacturer to ProductionBatch. The link and its inverse belong to the installed revision. A new lot arriving in Iceberg changes none of these definitions.

## Step 1. Bootstrap and persistence

1. Prepare the schema under the existing installation migration lock. Import the legacy types, interfaces, relationships and output mappings only when the catalog has no active revision. Reject incompatible seeds atomically. Preserve the existing ledger, publications, application assignments and identifiers.
2. Give each revision a parent, catalog, author, summary and timestamp. Keep one active pointer per catalog. Store immutable membership rows per revision. Use composite foreign keys for owners, implementations, endpoints and mappings. Enforce unique roles at each endpoint. Index reverse references and history.
3. Use stable API identifiers within each kind and property identifiers within an owner. Keep display labels editable. Reserve removed identities against accidental reuse. An explicit restore can recover their previous definitions.
4. Persist proposed edits and their base separately. A draft's JSON edit map records an engineer's intent. The active model and every historical snapshot must be reconstructible from relational rows alone. JSON is the HTTP exchange format.
5. After import the operator can supply an inventory containing just approved infrastructure and pipelines. On restart the spoke resolves customer types from PostgreSQL. Never reconcile later registry edits into the live ontology. Retain original files for migration comparison.

## Step 2. Management interface

The routes below are relative to `/ontology/management`. They inherit installation scope. Reject a caller-supplied customer selector. Keep author names as reported provenance until authentication is available. Deploy only in a trusted environment.

| Operation | Purpose |
| --- | --- |
| `GET /model` | Read the active revision, interfaces, object types, link types and mappings in one request. |
| `GET /revisions` and `GET /revisions/{id}` | Page through history and inspect any retained selection. |
| `POST /changes` | Save a proposal against an explicit base revision with author and reason. Accept edits by identifier or an earlier revision to restore. |
| `GET /changes` and `GET /changes/{id}` | Find proposals and resume work from another editor. |
| `PUT /changes/{id}` | Replace pending edits using the expected draft version. Invalidate prior review. |
| `POST /changes/{id}/runs` | Submit candidate validations for changed output mappings and their dependents. |
| `POST /changes/{id}/validate` | Resolve the full candidate, calculate changes, check dependencies and return issues and a review token. |
| `POST /changes/{id}/activate` | Apply exactly the reviewed candidate. Return its immutable revision. |
| `POST /changes/{id}/discard` | Close a pending proposal with a version check. Retain its provenance. |

Edits replace a named member in a section. An omitted member is unchanged. An explicit null removes it. Submit related definitions together so a link can point to another type added in the same proposal. Save incomplete drafts without exposing them to readers. Reject malformed requests with 422, unknown resources with 404 and stale submissions with 409. Report semantic errors during review so an editor can present them before activation.

## Step 3. Resolution and compatibility

- Resolve interfaces and properties first. Validate keys, titles, required values, field types and role guarantees. The first serving adapter follows the current string `ref` and `label` convention. Bind only compatible published shapes. The mapping pipeline handles raw renaming and conversion.
- Validate both endpoint IDs, unique forward and reverse roles, compatible interfaces, foreign-key references and the exact two-column composite key of a pair output. A business cycle is valid. A missing endpoint is invalid.
- Show added, changed and removed members, affected pipelines and selected application resources. Include endpoint dependencies when a type changes. Require the FDE to resolve incompatible selections in Registrar before activation. A label change leaves identity intact.
- Keep unbound definitions discoverable through management. Only mapped resources appear in the existing serving catalog. A definition alone creates no business records. Runtime data validation and publication remain separate gates.

## Step 4. Activation, reads and recovery

1. Lock the proposal and the installation's active pointer in one transaction. Recheck the expected base, draft version, reviewed content, installed dependencies and Contracts. Coordinate Contract saves with the same pointer. If another writer won, return a conflict and leave the last active revision intact.
2. Insert the revision and all members, record the result against the proposal and advance the pointer atomically. A retry returns the committed result. A no-op preserves the active revision. No Iceberg writes or deployments occur during activation.
3. Resolve one immutable model per request. Never mutate a shared process-wide type dictionary during activation. Other API replicas and refresh planners must see the change without restarting. Pin the revision for manual and scheduled work and use the original revision for replay. Leave pre-migration history distinguishable.
4. To roll back, propose a retained revision against today's base. Check its dependencies again and activate it as a new revision. Review the exact retained publications for changed managed mappings and their impact on current Contracts. An earlier revision without a recorded publication needs a new validation run for that mapping. Keep intervening history intact.

## Step 5. Verification and rollout

- Exercise the public interface against isolated PostgreSQL schemas and temporary Iceberg catalogs. Compare factory, fleet and manufacturer registrations, then restart without customer type and link declarations. Exercise both directions of a relationship.
- Add an unbound type, bind a compatible output, and test invalid properties, duplicate roles, absent targets, incompatible outputs, stale edits and protected application resources. Confirm failed changes never reach readers.
- Race two proposals, simulate a failed write, retry activation, discard a draft and restore a prior model. Check history, publication visibility, run pins and replay. Run existing API, worker and application tests and regenerate OpenAPI.
- Before an operational rollout back up the ledger, compare the proposed import in a disposable copy and drain old workers. Start the upgraded API, verify the active model and Contracts, then start upgraded workers. Keep the old registry until comparison passes. A pre-migration binary cannot interpret new revisions.
- Follow with caller authentication and authorization, migration tooling for breaking contracts and performance measurements on representative larger ontologies. SDK and MCP work should reuse the HTTP operations once these behaviors are stable.
