# How Foundry manages and exposes ontology definitions

**Research note, 20 December 2026.** Foundry supports several ways to work with an ontology. The key question for our [metamodel](../architecture/ontology-metamodel.md) is where an FDE goes to recover the current definition after closing their editor.

## Who defines the schema?

**Platform-managed resources.** [Ontology Manager](https://www.palantir.com/docs/foundry/ontology-manager/overview/index.html) lets users define and maintain types directly in Foundry. [Ontology branching](https://www.palantir.com/docs/foundry/ontologies/branching-ontology) lets teams isolate and review changes before merging them. [Palantir's MCP tools](https://www.palantir.com/docs/foundry/palantir-mcp/available-tools) can create object and link types on a branch. An engineer can therefore change the platform model from an editor without keeping the authoritative definition in an external repository.

**Code-managed resources.** In [SuperRepo](https://www.palantir.com/docs/foundry/superrepo/core-concepts), a developer declares object types, properties, links, interfaces and actions in TypeScript. The [Maker library](https://github.com/palantir/osdk-ts/blob/main/packages/maker/README.md) provides declarations such as `defineObject` and `defineLink`. For entities managed this way, the code is authoritative. The build compiles the declarations and deployment installs the resulting resources in Foundry. Palantir labels SuperRepo beta and availability varies by enrollment.

[Existing types](https://www.palantir.com/docs/foundry/superrepo/overview) created in Ontology Manager can also be imported into SuperRepo, and deployed types defined in code appear in the UI.

**Application access.** [Developer Console](https://www.palantir.com/docs/foundry/developer-console/overview) generates an [Ontology SDK](https://www.palantir.com/docs/foundry/ontology-sdk) for application code. The [MCP workflows](https://www.palantir.com/docs/foundry/palantir-mcp/example-mcp-workflows) distinguish changing the ontology from generating an SDK version. A generated class describes a resource the application can use. SuperRepo can regenerate these bindings locally as definitions change.

[Ontology Manager](https://www.palantir.com/docs/foundry/ontology-manager/export-import) also supports JSON export and import. A user can export the working state, edit it locally, import it and review the changes before saving. Palantir warns that the exported schema can change. This exchange format tells us little about the metadata service’s internal database.

## What does Foundry store and query?

The [backend architecture](https://www.palantir.com/docs/foundry/object-backend) assigns type definitions to the Ontology Metadata Service and indexed business records to object databases. [Ontology SQL](https://www.palantir.com/docs/foundry/sql-warehousing/ontology-sql) translates object types, interfaces and many-to-many relationships into queryable tables over Object Storage v2. It supports read-only queries. Neither reference specifies the database engine or physical table layout behind the metadata service.

## How this maps to our spoke

Foundry separates the [Ontology Metadata Service and Object Set Service](https://www.palantir.com/docs/foundry/object-backend). The former defines which types and relationships exist. The latter serves object reads, searches and aggregations. Our Ontology API covers both responsibilities. Its metadata operations and proposed PostgreSQL catalog are the counterpart to OMS. We have no need for a separate deployment to make that distinction.

| Responsibility | Our design |
| --- | --- |
| Manage definitions | An FDE will read the installed revision and submit changes through the API, management SDK or MCP. The spoke will validate the proposal and retain the review history. |
| Store metadata | PostgreSQL will hold the customer's versioned definitions and bindings in relational tables. An ontology revision identifies what a `ProductionLot` means and which pipelines supply it. |
| Query data | Applications use the [Ontology HTTP API](../architecture/ontology.md#http-between-products-and-ontology) for object lookup, link traversal and dataset queries. The [Python client](../../modules/ontology/apps/sdk/application/README.md) wraps these requests. |
| Execute work | The [pipeline runtimes](../../modules/ontology/apps/api/src/ontology/engines.py) use DuckDB locally or Spark for distributed work. The [publication reader](../../modules/ontology/apps/api/src/services/ontology/publication/reader.py) also uses DuckDB internally for aggregation and ordering linked references. Applications choose the operation and leave engine selection to Ontology. |
| Store records | Iceberg holds raw and published rows. A refresh can change the row for `LOT-0042` without changing the definition of `ProductionLot`. |

Our [chosen workflow](../architecture/ontology-metamodel.md#platform-managed-ontology) follows the platform-managed path with writes through the API and read-only Ontology and Pipelines views. The [storage proposal](ontology-definition.md#evolution-and-installation) describes our PostgreSQL design. Foundry’s public documentation leaves its own storage layout unspecified.
