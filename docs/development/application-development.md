# From application registration to a working customer workflow

**Initialization is platform registration.** An FDE creates a stable application instance in Registrar. They can do this before writing code or for an application that already runs. The first customer milestone is a user completing a task and seeing the saved result. The next is another application using a selected fact from that transaction.

## Critical path

The application team can develop its React frontend, API and transactional store independently of registration. Registration becomes a prerequisite for application-scoped Ontology reads. A workflow that needs a live input must satisfy that dependency before the user can complete the task.

```mermaid
flowchart TD
    A["1. Build or use a React application and its own API"] --> C["3. Save and reopen a transaction"]
    B["2. Register the instance in Registrar"] --> I["Bind and read Ontology inputs when needed"]
    I -->|Only for tasks needing live inputs| C
    A --> S["Preview the React application in the shell"]
    C --> U["Useful customer workflow"]
    C --> D["4. Expose selected committed facts"]
    D --> E["5. Sync to raw Iceberg and publish a dataset"]
    O["Existing PostgreSQL connector and pipeline runtime"] --> E
    E --> F["6. Read the result in Analytics"]
    R["Analytics registration and Contract"] --> F
    U -.-> M["Later. Customer maintenance and formal validation"]
    U -.-> P["Later. Product team publishes a reusable solution"]
    P -.-> Q["Another FDE discovers and adopts it"]
```

| Step | Responsibility | Current position |
| --- | --- | --- |
| 1. Repository | The FDE owns the application source. React is standard and the backend runtime is open. | Use [products/](https://github.com/jakegill-harmonyai/product-catalog) for conventions if helpful. Existing layouts work too. |
| 2. Initialization | Registrar records an instance and returns its stable ID. | Implemented. No repository, running service or release is required for a new application. |
| 3. Transactions | The application's API validates and commits its records. React loads the saved result by ID. | Exercise the existing dashboard workflow in Analytics through a restart. |
| 4. Outputs | The application owner selects committed facts for an independent reader. | Proposed first example uses a versioned PostgreSQL view. |
| 5. Ingestion | The FDE configures an approved source, sync and pipeline. | Reuse the [existing connector](../../modules/ontology/docs/connectors.md#configure-sql-reads) to trace a record to a publication. |
| 6. Consumption | The FDE provides the dataset through the consuming application's own Contract. | Reuse [input mapping](input-mapping.md) and check that a refresh counts the record once. |

See the [case study](../research/application-development.md) and [steps 1–3 plan](application-registration.md). The [Stage 4 SDK and MCP plan](ontology-sdk-and-mcp.md) takes the shift exception example below through a pipeline, a reviewed Contract and a working chart in Analytics.

## Project initialization and repository structure

See [Acme Inspections](customer-applications.md) for the recommended repository tree and the distinction between application data requirements and the customer’s saved configuration.

Register once per application instance in the spoke. Keep the registration ID separate from the repository name, software release and database record IDs. A release change can preserve the same instance. The application chooses how to run locally and how to maintain its schema.

The [Analytics repository](https://github.com/jakegill-harmonyai/product-catalog/tree/main/analytics) illustrates one layout with React in `apps/web` and a backend in `apps/api`. Platform integration depends on the shell and Ontology interfaces the application uses. Repository paths and API runtimes are outside those interfaces.

## How an application transaction surfaces

Use a small example. A shift lead records an exception against a lot and later resolves it.

1. **In the application.** The API owns the state change. It commits a stable exception ID, subject reference, status, timestamps and private notes in PostgreSQL. The response and subsequent detail page use the committed record. A slow or failed downstream sync cannot undo a successful save.
2. **At the application boundary.** The proposed `published.exceptions_v1` view exposes one row per submitted exception. Include the exception ID, subject reference, status and timestamps. Omit drafts and private notes. A resolved exception retains its ID and changes status. Give the connector a reader limited to the view.
3. **In Ontology.** Configure the view as an approved PostgreSQL resource. Run a full sync into raw Iceberg, then refresh a pipeline that maps the snapshot to a dataset. The FDE chooses how a local subject reference relates to the customer's object types. Start with an explicit refresh so the FDE can inspect each step.
4. **In Analytics.** Provide the dataset through Analytics’ own Contract. Group by status. Resolving one exception should move one count from open to resolved after the refresh. The total stays constant. The application can show the new status immediately while Analytics still shows the previous publication.

The view describes what an application **produces**. `ApplicationRequirements` describes what it **consumes**. For a workflow requiring a live lot lookup, the FDE registers the application, binds its input and reads the subject before recording the exception. That particular workflow depends on the input. Project creation and local persistence remain independent.

## Work that can proceed alongside the critical path

- **Registrar and shell.** Reuse registration, the [application ID](../../modules/registrar/README.md) and [hosted entry](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/web/hosted/entry.tsx). Make it possible to preview one local frontend and API in the workspace without a production release.
- **Ontology.** Agree on the example view, supported types, key and refresh behavior. The application team can inspect the view directly while the Ontology team exercises ingestion with a matching fixture. Join the two at step 5. The existing connector still needs an approved connection and a reachable source database.

Shipyard continues to deliver platform services. It has no role in the application transaction or the choice of output fields.

## Later work

| When | Work to consider |
| --- | --- |
| After an FDE can build a useful workflow | Use feedback from the workflow to refine the SDK and editor tools |
| Once live customer implementations need ongoing care | Customer maintenance, formal requirements validation, fork lineage and product-engineer review of upstream fixes |
| Once a working application is worth sharing | Product engineering packages and publishes a reusable solution. A second FDE can then discover it, inspect its requirements and adopt or fork it through Marketplace. |

Recognizing a recurring customer need and deciding what can be generalized is an FDE skill. Product engineers can turn a proven implementation into a maintained shared release.

Operational application deployment, authentication and identity remain deferred.
