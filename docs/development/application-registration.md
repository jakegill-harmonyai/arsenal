# Application registration and the first transaction

**Decision for [steps 1–3](application-development.md#critical-path).** Initialization means registering one application instance in Registrar. The FDE owns the source. React is the frontend standard. The application team chooses the API language, runtime, framework, build tools and migration mechanism.

## What happens when an FDE initializes an application

1. Open **Registrar → Applications → Register application**. Choose **New** and supply a name, owner and purpose. The FDE may already have working code or may still be defining the task.
2. Save the registration. Registrar assigns a stable application UUID in this spoke. Initialization is complete. Renaming the application or linking an installation later preserves the ID.
3. If the application needs Ontology data, use **Contract** to provide resources or bind named inputs. Configure the backend with the local Ontology URL and the registration UUID. The application can use the HTTP interface from any runtime.
4. Build or connect the React frontend and application API in the team's own repository. This work can begin before registration. Publishing a frontend in the shell and deploying a workload are separate operations.

A registration creates no source files, databases, credentials, shell routes or deployments. It grants no data by default. A customer fork receives a new registration and independent selections. An installation reference records which release is linked. It does not replace the application UUID.

## 1. Repository conventions are optional

Use [Analytics](https://github.com/jakegill-harmonyai/product-catalog/tree/main/analytics) or [Explorer](https://github.com/jakegill-harmonyai/product-catalog/tree/main/explorer) as examples when useful. A team can keep its existing layout, including separate repositories for frontend and backend. Registrar needs no repository access, project template or runtime selection.

| Concern | Platform expectation | Application team's choice |
| --- | --- | --- |
| Frontend | React. When hosted, implement the [shell module interface](../../modules/shell/apps/sdk/index.ts) and use the supplied navigation and API base. | Route structure, feature organization and local tooling. Our products demonstrate TypeScript, shadcn and Lucide. |
| Backend | The React frontend calls its own backend for application operations. Use [application-scoped HTTP reads](../../modules/ontology/README.md#application-contracts) for Ontology data. | Runtime, framework, internal routes, client library and persistence code. |
| Transactions | The owning application decides which state changes are valid and commits them in its own store. | Schema, migrations, local startup and tests. PostgreSQL is the current example. |

## 2. Registration exists today

The [registration interface](../../modules/registrar/apps/api/src/schemas/application.py) and [routes](../../modules/registrar/apps/api/src/routes/applications/router.py) already support custom, installed and fork registrations. [Overview](../../modules/registrar/apps/web/src/App.tsx) offers a copyable `ONTOLOGY_APPLICATION_ID` setting. The [Contract editor](input-mapping.md) handles resource selection and named inputs.

**Proposed improvement for applications that consume Ontology.** Show a copyable example of the scoped HTTP request beside the existing ID. Use the application's chosen Ontology base URL. The URL reachable from a developer laptop may differ from the one reachable inside the spoke. Keep both in environment configuration.

```http
GET /applications/{application_id}/ontology/publications
GET /applications/{application_id}/ontology/inputs
```

The first request lists visible datasets. The second describes named input readiness. An application that needs neither can skip both. The [editor preview](../../modules/registrar/apps/api/src/services/ontology.py) reads from the full inventory so an FDE can inspect a resource before sharing it. A scoped request shows the effect of the saved Contract. Only a request from the application environment also verifies the backend's connectivity and configuration.

The UUID selects a Contract. Authentication and service identity remain deferred.

## 3. Prove a transaction in an existing application

Use an isolated Analytics instance to exercise the [application-owned dashboard workflow](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/canvas/service.py). No new product is required.

1. Register the instance or reuse its registration. If the dashboard needs factory data, provide a dataset and check it through the scoped HTTP interface.
2. In React, save a dashboard with a distinctive title. Capture the returned dashboard ID and its detail URL.
3. Restart the application with its database retained. Open the URL in a fresh browser. Confirm the same ID and title come from an independent API read. Check the saved dashboard definition separately from any chart refresh.
4. Exercise a rejected edit and reopen the same dashboard. The prior committed definition should remain intact.

This demonstrates the application-owned write path. A customer application can implement the same behavior in another language without changing its registration or the platform. The [next step](application-development.md#how-an-application-transaction-surfaces) is deciding which committed facts to expose to other applications. An input Contract never publishes the application's private tables.

## Scope

Use the [case study](../research/application-development.md) to compare registration, platform connectivity and record ownership. Registrar has no source generation or repository provisioning role. New SDKs, deployment, Marketplace and ongoing customer maintenance remain deferred.
