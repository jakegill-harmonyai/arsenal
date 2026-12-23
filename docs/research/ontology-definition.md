# A canonical ontology definition for the spoke

**Revised recommendation.** Keep the authoritative ontology in the customer's spoke as versioned relational metadata in PostgreSQL. An [ontology revision](https://github.com/jakegill-harmonyai/shipyard/blob/main/GLOSSARY.md#business-model) selects the definitions and pipeline bindings that apply together. Expose that selection as versioned JSON through the API. An FDE can change it from an editor without maintaining a separate copy in Git.

An FDE should be able to declare a production lot type before connecting the ERP. Later they can change the ERP mapping without changing the type, and refresh rows without changing either. The application can keep the same requirement for an inspectable subject. It becomes usable when compatible data is available.

## One inspection, three customers

The same [subject](../../modules/ontology/apps/api/examples/subjects.yaml) and [inspection](../../modules/ontology/apps/api/examples/observations.yaml) pipeline definitions appear in three installations. The inspection pipeline requires a subject implementing `Inspectable@1`. Its output contains a string called `subject_ref`. Which kind of object does it identify?

| Installation | Target of `Inspection.subject` | How the inspection gets the reference |
| --- | --- | --- |
| [Factory](../../modules/ontology/apps/api/examples/registry.spoke.yaml) | `ProductionLot` | [Lot number on the inspection](../../modules/ontology/apps/api/examples/erp/observations.yaml) |
| [Fleet](../../modules/ontology/apps/api/examples/registry.fleet.yaml) | `Vehicle` | [Vehicle reference on the inspection](../../modules/ontology/apps/api/examples/fleet_observations.yaml) |
| [Manufacturer](../../modules/ontology/apps/api/examples/registry.manufacturer.yaml) | `ProductionBatch` | [Lookup from inspection to batch](../../modules/ontology/apps/api/examples/manufacturer_observations.yaml) |

The current [binding service](../../modules/ontology/apps/api/src/services/ontology/binding/service.py) saves a pipeline and source mapping. The [installation loader](../../modules/ontology/apps/api/src/lib/installation.py) supplies the concrete target and reverse role from the registry. Copying pipeline definitions into PostgreSQL alone would leave the question unanswered. The installed ontology must preserve **which type each role reaches**.

## What the platforms represent

**Palantir Foundry separates a type’s identity from its name and its records.** The [object type API](https://www.palantir.com/docs/foundry/api/v2/ontologies-v2-resources/object-types/get-object-type) returns a resource identifier (RID), API name, display name and primary key. Individual properties have RIDs too. In [Maker](https://github.com/palantir/osdk-ts/blob/main/packages/maker/README.md), an object can map an interface property such as `employeeId` to its own `id`. A one-to-many link names both traversal roles and the foreign key on the many side. [SuperRepo](https://www.palantir.com/docs/foundry/superrepo/core-concepts) compiles these declarations into a versioned Marketplace product. That version identifies the release.

**C3 AI separates source records from business entities.** A [Type declaration](https://docs.c3.ai/docs/platform/8.12/topic/types) lives in a `.c3typ` file inside a [versioned package](https://docs.c3.ai/docs/platform/8.12/topic/package-structure-manifest). [Entity fields](https://docs.c3.ai/docs/platform/8.12/topic/di-data-model-create-entity) can reference other entities through foreign keys. A [Transform](https://docs.c3.ai/docs/platform/8.12/topic/di-data-pipeline-workflow) maps incoming fields to the target. C3’s optional Canonical Type lets several sources share an intermediate schema. It holds no records.

**Cognite Data Fusion shows what survives an authoring round trip.** Publishing [DML](https://docs.cognite.com/cdf/dm/dm_graphql/dm_data_modeling_language) produces schema objects from which Cognite regenerates the authoring text. A data model groups [views](https://docs.cognite.com/cdf/dm/dm_concepts/dm_containers_views_datamodels) identified by space, external ID and version. Views map stored container properties to logical fields and describe direct relations or edges. Changing an edge’s direction requires a new view version. Redirecting a property to another container can retain the version. Consequently, a consumer’s compatible version alone cannot identify the exact mapping used for a historical result.

**Azure Digital Twins provides a direct JSON precedent.** A [DTDL model](https://learn.microsoft.com/en-us/azure/digital-twins/concepts-models) gives an interface an ID and can restrict a relationship to a particular target type. [Uploading a new model version](https://learn.microsoft.com/en-us/azure/digital-twins/how-to-manage-model) leaves existing twins on their previous version until migrated. That distinction between declaring a model and adopting it is useful for a spoke with live applications.

**Apache Iceberg offers a useful test for field identity.** [Column IDs](https://iceberg.apache.org/docs/latest/evolution/) survive renames. Dropping a column and adding another with the old name gives the new column a fresh ID. The [table specification](https://iceberg.apache.org/spec/) also distinguishes a schema ID from a data snapshot ID. The same distinction matters when a factory refreshes its lots without changing what a lot means.

## What an FDE needs in an editor

[Foundry](foundry-ontology-as-code.md#who-defines-the-schema) supports both platform-managed and code-managed resources. [Cognite's SDK](https://cognite-sdk-python.readthedocs-hosted.com/en/latest/generated/cognite.client.AsyncCogniteClient.data_modeling.views.apply.html) can apply views directly, while its [Toolkit](https://github.com/cognitedata/toolkit) also supports deployments from version-controlled configuration. C3's file-based model can use a [database-backed package store](https://docs.c3.ai/docs/platform/8.12/topic/package-store-overview) with optional Git synchronization.

These platforms make different choices about ownership. For our FDE, the important test is whether a second engineer can discover, review and continue the work using only access to the spoke. The [management SDK](../architecture/ontology-metamodel.md#ontology-as-code) should operate on definitions already there. A reusable product can supply templates for review. Application code can consume the resulting model without maintaining those templates.

## Proposed representation

The example below shows the logical definition an API could export for the factory. Both types can exist before a source is configured. A normal edit would submit a proposed change against a base revision. An export lets another tool inspect the full selection or prepare an import for review. For brevity the fragments below omit the installation and revision IDs.

```json
{
  "formatVersion": 1,
  "interfaces": {
    "Inspectable@1": {
      "properties": {
        "ref":   {"type": "string", "nullable": false},
        "label": {"type": "string", "nullable": false}
      }
    },
    "Inspection@1": {
      "properties": {
        "ref":          {"type": "string", "nullable": false},
        "label":        {"type": "string", "nullable": false},
        "completed_at": {"type": "instant", "nullable": false}
      },
      "roles": {"subject": {"targetInterface": "Inspectable@1", "count": "1"}}
    }
  },
  "objectTypes": {
    "production_lot": {
      "apiName": "ProductionLot", "implements": ["Inspectable@1"],
      "key": "ref", "title": "label"
    },
    "inspection": {
      "apiName": "Inspection", "implements": ["Inspection@1"],
      "key": "ref", "title": "label"
    }
  },
  "linkTypes": {
    "inspection_subject": {
      "apiName": "Inspection.subject",
      "source": "inspection", "target": "production_lot",
      "forward": {"role": "subject", "count": "1"},
      "reverse": {"role": "inspections", "count": "0..*"}
    }
  }
}
```

The interface requires exactly one inspectable subject. The link picks a concrete target in this installation. A lot can have zero or more inspections. Define the link once and derive navigation in both directions. The reverse role adds no pipeline dependency.

- **Identity.** The map key is a stable ID within its ontology and kind. A property's ID is scoped to its declaring type or interface. Keep IDs through display changes and reserve deleted IDs. An API name change needs compatibility review. An individual object is identified by its installation, type ID and `ref`. Two types can both have record `42`.
- **Properties.** In V1, implementing an interface supplies its named members. Types may add local properties. Reject conflicting members and require explicit implementation even when shapes match. Start with the [existing scalar types](../../modules/ontology/apps/api/src/ontology/model.py) and required string key and title. Preserve nullability and units where declared.
- **Relationships.** Validate endpoint IDs, role uniqueness at each endpoint, target interfaces and allowed counts. Check actual references and multiplicities on data before publication. A business relationship can form a cycle. A pipeline execution dependency must remain acyclic.

### How rows supply those definitions

A separate mapping describes how each pipeline output populates the declared types and links. This is an illustrative fragment for the same two types.

```json
{
  "objects": {
    "production_lot": {"pipeline": "subjects@1", "fields": {"ref": "ref", "label": "label"}},
    "inspection": {
      "pipeline": "observations@1",
      "fields": {"ref": "ref", "label": "label", "completed_at": "completed_at"}
    }
  },
  "links": {
    "inspection_subject": {
      "kind": "foreign_key", "pipeline": "observations@1",
      "sourceField": "ref", "targetField": "subject_ref"
    }
  }
}
```

Here `fields` maps logical properties to published columns. `subject_ref` supplies the link. Existing projections can still expose that column where allowed. The factory's separate [Inspected With](../../modules/ontology/apps/api/examples/lot_gauges.yaml) link uses a pair of columns, `lot_ref` and `gauge_ref`, on a dedicated output. Both strategies expose the same traversal API.

Keep three decisions distinct.

| Decision | Owner and artifact |
| --- | --- |
| How does an ERP column become a published field? | The pipeline author defines a [PipelineDefinition](../../modules/ontology/apps/api/src/ontology/model.py). The FDE selects raw columns and lookups in a pipeline binding. |
| Which output supplies a business type or link? | The FDE assigns the output using the mapping above. A standalone dataset such as [Failures by site](../../modules/ontology/apps/api/examples/inspections.yaml) remains a dataset. |
| Which resources may an application use? | The application author can declare [ApplicationRequirements](../architecture/ontology.md#contracts). Its Contract selects local resources and maps named inputs independently. |

Keep SQL, runtime settings, credentials, application assignments and business records outside the definition. The [Ontology API](../architecture/ontology.md#http-between-products-and-ontology) handles queries. The [execution engines](../architecture/ontology-metamodel.md#service-responsibilities) are DuckDB and Spark.

## Evolution and installation

| Identifier | What changes it | What stays stable |
| --- | --- | --- |
| `formatVersion` | A change to how tools interpret the document | A new customer type uses the existing format. |
| `Inspectable@1` | Publish a new interface version to change its guarantees. Preserve the old version for existing consumers. | A different concrete type can implement the same interface. |
| Ontology revision | Record a new immutable selection when definitions or bindings change. | A delivery under unchanged mappings keeps the revision. |
| Run ID and Iceberg snapshot | A refresh executes and publishes new records. | A prior run still identifies the revision and snapshots it used, subject to retention. |

**Validate.** Use [JSON Schema 2020-12](https://json-schema.org/draft/2020-12/json-schema-core) for document structure and a shared resolver for cross-references and compatibility. Reject duplicate IDs before parsing into maps, unsupported format versions and unknown fields. Compare normalized documents by ID. Ignore map ordering, apply explicit defaults and preserve order where meaningful. The same checks apply to imports and SDK changes. Exporting and reimporting an unchanged revision must preserve its meaning.

**Review.** Resolve the full candidate against a specific base revision. Show affected types, bindings and application Contracts. Changing a display label preserves references. Replacing a key, narrowing a role or redirecting an existing link to a different type needs explicit migration review, even when both targets implement the same interface. Preserve existing Contract selections until reviewed. Never grant a replacement resource automatically.

One migration detail matters for today's applications. In a separate check against the [Contract service](../../modules/ontology/apps/api/src/services/ontology/contract/service.py), changing only the run or source binding ID kept the same definition fingerprint. Substituting a hypothetical `subjects@2` for `subjects@1` changed it even with identical fields. A pipeline upgrade can therefore invalidate a selection, while a source remap can change its meaning undetected. Keep the current checks during migration. Show affected Contracts in the diff and require review of source or producer changes before activation.

### Relational storage and activation

The schema below describes the constraints the service needs. Table names and physical indexes remain open.

| Records | Invariant |
| --- | --- |
| Change set | The spoke stores the base revision, proposed edits, author and review status. Editing a proposal invalidates any earlier validation of that proposal. |
| Ontology revision | Each immutable revision records its predecessor, if any, the accepted change set and the activation time. One pointer per installation selects the active revision. |
| Type, property and interface membership | Stable IDs identify members across revisions. Each revision selects exactly one version of each member. A property must resolve its owner within that revision. |
| Interface implementations and links | Composite foreign keys include the revision and endpoint ID. Both ends of a link must exist in that revision. Unique constraints protect role names at each endpoint. The resolver checks interface compatibility and cardinality rules. |
| Output mappings and pipeline bindings | Separate records connect properties and links to published fields and pin the exact pipeline versions and source bindings. A definition may have no mapping yet. |

For example, resolving `Inspection.subject` in a historical factory revision must reach that revision's `ProductionLot`, even if a later revision redirects the link. Scope foreign keys and joins to the selected revision. Index the reverse lookups used to find dependent links, bindings and applications. JSONB can hold optional extensions or cached exports. The service must be able to regenerate the export from the relational records.

**Activate.** Validate a candidate against its base and show the diff before taking a write lock. In one PostgreSQL transaction, lock the active pointer, verify the base revision and reviewed change set, recheck dependencies that could have changed since review, record the approved revision and audit entry, then advance the pointer. Reject a stale base and return the current revision for comparison. An error rolls back the entire change. Reapplying the current selection is a no-op.

**Read.** Resolve the active revision once per request and use that ID for every metadata lookup. A reader that started before activation can finish against the old immutable revision. The next request can resolve the new one.

**Serve.** Keep the last compatible publication visible during validation. Mark unbound types as defined and unavailable to consumers. Pin the ontology revision when submitting a run. Readers must resolve a compatible publication for that selection. An older run finishing late cannot replace the selected revision's data. To roll back, reactivate the earlier selection through a new revision after checking its retained dependencies. Metadata activation alone makes no guarantee of simultaneous data publication across pipelines.

## Why this approach

The first proposal treated the portable JSON example as the storage model. The experiment below establishes that the format can carry the meaning between processes. It did not measure storage performance or test concurrent edits. PostgreSQL can commit either JSONB or relational changes atomically. The deciding factors here are reference integrity and how often the service must answer questions such as “Which links would this type change affect?”

| Choice | Benefit | Cost |
| --- | --- | --- |
| Relational metadata with a JSON API | Foreign keys and uniqueness constraints protect references. Indexed joins support dependency review. Clients can exchange a complete model without learning the table layout. | Maintain a resolver and test that exports and imports preserve the same model. |
| One JSONB document per revision | Simple snapshot reads and whole-document replacement | More reference checks move into application code. Dependency searches need document traversal or additional indexes. |
| Extend today's pipeline YAML | Smallest initial change | The same pipelines can represent different business models. The customer still needs the registry to recover the concrete types. |
| Use RDF and [SHACL](https://www.w3.org/TR/shacl/) | Standard vocabulary and validation for RDF graphs | Revision activation, pipeline mappings and application compatibility still require design. Revisit if RDF interchange becomes a requirement. |

## What the case study verified

An isolated Python experiment loaded the three registries through the existing installation loader, using a temporary local catalog for each. It compared the parsed subject and inspection pipeline definitions, exported the proposed documents and reconstructed the following metadata in a fresh process using only JSON.

| Registry | Object types | Links | Standalone datasets left outside the definition | Subject target |
| --- | ---: | ---: | ---: | --- |
| Factory | 3 | 2 | 2 | ProductionLot |
| Fleet | 2 | 1 | 1 | Vehicle |
| Manufacturer | 2 | 1 | 1 | ProductionBatch |

All three matched the original type names, interfaces, keys, output fields, nullability, link endpoints, roles, cardinality and backing fields. The two shared pipeline definitions were identical across all installations. Redirecting a mapping to a new pipeline identifier left the logical definition unchanged. A display change preserved identity. Five invalid variants failed validation, covering a missing endpoint, an incompatible Gauge target, a duplicate role, a nullable key and a multi-valued subject.

The experiment inferred candidate interfaces from these fixtures and assigned stable IDs explicitly. A migration needs human review of which fields are genuine guarantees. The checks cover metadata only. Testing actual data compatibility, PostgreSQL activation and historical reads remains future work.

## First implementation steps

1. **Import and compare.** Build a reversible importer from the existing registry into the relational model. Check all three fixtures against the current API. Verify that exporting and reimporting preserves IDs, endpoints, roles and field mappings. Standalone datasets must stay outside the ontology.
2. **Prove the spoke owns the model.** Restart a disposable installation without its customer registry, retaining platform configuration and approved runtime resources. From a fresh workstation, use only the API to discover the same definitions, dependencies, bindings and history. Verify object traversal.
3. **Exercise change control.** Define an unbound type, then bind it. Race two proposals against one base and verify only one activates. Inject a failure before commit. Verify that no partial changes survive, reproduce a prior run after remapping, and restore an earlier selection as a new revision.
4. **Add the management SDK.** Support discovery, proposals, validation, diff, activation and history from Python. Future MCP tools use the same endpoints. Keep application reads separate. Defer generated clients and code-managed packages.
