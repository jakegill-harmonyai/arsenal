# Registrar

**Local implementation.** Registrar is a spoke-local application where a forward deployed engineer (FDE) registers an application instance and decides which published data it can use. An FDE can start with a name and a data need, before the first line of application code exists.

Open **Registrar → Applications** in the [shell](shell.md). It sits alongside **Ontology** for exploring definitions and **Pipelines** for tracing how data is produced. Each application has one place to edit its [Contract](ontology.md#contracts).

## Catalog and Marketplace

Shipyard delivers Shell, Ontology and Registrar as [one application](../../deploy/README.md). Its Catalog tracks software releases, dependencies and distribution. An operational application such as Inspections can use platform interfaces and ship as ordinary images. Its local registration and data choices remain independent of deployment.

Marketplace will initially be a feature of Registrar. Its job is to help an FDE discover, reuse or fork a solution. A portable package could include pinned image references, optional source, Ontology definitions, pipelines, dashboard templates, `ApplicationRequirements` and documentation. The publishing team decides what to share. Credentials, customer data and instance Contracts stay local.

Shipyard could transport a versioned package into a disconnected spoke without interpreting its contents. Marketplace would interpret the package and coordinate with the local owners of each resource. This resembles the artifact delivery option in [Foundry products](https://www.palantir.com/docs/foundry/marketplace/foundry-products). A customer fork starts independently and product engineers review any upstream changes.

**Sequence.** Registration and [Contracts](ontology.md#contracts) are available. Registration initializes an application instance in the spoke. The [next priority](../development/application-registration.md) is to verify how an FDE uses that registration from an application they own. Then expose selected facts for another application to use. Product engineering can publish a reusable solution once one exists. Marketplace discovery follows publication. The [SDK and MCP plan](../development/ontology-sdk-and-mcp.md) covers editor access to registration and Contracts. The package specification and a separate Marketplace repository remain deferred. Registrar has no deployment controller.

## Current scope

Run [Registrar](../../modules/registrar/README.md) from the local shell. The [case study](../research/registrar.md) explains the three registration paths. Installation references are entered manually. Forks record provenance only. The implemented views are Applications, Overview and Contract. The editor supports previews, explicit exclusions, a change review and optimistic concurrency. Analytics and AI Search use the saved Contract for Ontology reads. Applications use React frontends. Their teams choose the backend runtime, repository structure and development tools.

## Register an application

Choose **Register application** and a starting point. This is the platform initialization step. An FDE can register an idea, work in progress or existing application without changing its source.

| Starting point | What the FDE does | What carries over |
| --- | --- | --- |
| Existing installation | Select **Installed application** and identify the local installation and release, for example Analytics. | The installation name and version entered by the FDE. Import any `ApplicationRequirements` separately. |
| [Customer fork](vision.md#customer-forks-in-the-catalog) | Choose **Fork** and record the source release and the new application name. Review which requirements still apply. | Parent release metadata. The fork gets a fresh identity and empty selections. An FDE can import requirements separately. |
| Custom application | Choose **New**, enter a name, owner and purpose, and save. Link a release when one exists. | No prerequisite repository, running workload, shell entry or data requirement. |

Registration creates a stable instance ID in this spoke. Keep it across renames and upgrades. Two installations of one release can have distinct identities and Contracts. Registering a fork records its origin. The FDE still creates and tests the code fork through the normal development workflow.

The FDE makes the association explicitly. A shell entry, a healthy workload or a new release never grants access. An application that needs no Ontology data can stop here.

## Work inside an application

| View | Purpose |
| --- | --- |
| **Overview** | Show the instance ID, name, purpose, owner, origin and linked installation when available. Show missing data separately from deployment health. |
| **Contract** | Compare what the application needs with what Ontology publishes. Select, preview and save the resources for this instance. |
| **Credentials** | Eventually issue, rotate and revoke credentials for the same identity. Rotation preserves the Contract. |
| **Development** | Proposed guidance for configuring the application backend and checking a scoped read. The existing Overview and Contract views can host this guidance. |

### Register Gauge Calibration before writing code

1. Register **Gauge Calibration** as a custom application. Open **Contract**. Registrar requests local publications and any saved Contract from Ontology.
2. Select the `ProductionLot` and `Gauge` object types and the [Inspected With](../../modules/ontology/docs/links.md) link type (`InspectedWith`). Preview a lot and the gauges used to inspect it. Include the *Failures by site* dataset and leave *Production plan* excluded.
3. Review **Provided** and **Not provided**. Ontology validates the selection, including both endpoints of the link. On save, Ontology stores the Contract against the registered instance ID. This is how Ontology learns about the consumer. It needs no inventory of other applications.
4. Develop against those resources locally. Publish the tested [application release](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md) through Shipyard and link the installation to the existing registration. The application owns its calibration rules and transactions.

For an application that discovers data at runtime, the FDE can select resources directly. When a product declares `ApplicationRequirements`, also show **Required** and **Optional** inputs and let the FDE bind compatible resources. Distinguish an excluded dataset from an unmet requirement. A new publication stays unselected until an FDE adds it. A failed save leaves the last accepted Contract intact.

## Runtime and ownership

Registrar owns registration records and the editor. Ontology owns the authoritative Contract. Applications that need Ontology data call its [HTTP interface](../../modules/ontology/README.md#application-contracts) from their backend using a client of their choice. Each backend uses its configured registration UUID to select its Contract. Ontology applies it to discovery, direct reads, queries, extracts and link traversal. The client never infers which application is running.

Existing reads continue while Registrar or the hub is offline. Withdrawing a resource affects only that Contract and requires no rollout. The application keeps its saved references and reports unavailable data. Retirement must revoke access before deleting the registration. Uninstalling a workload and retiring an identity are separate operations.

Shipyard delivers software through its [spoke agent](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/requirements.md#networking). The agent initiates all communication with the hub, reconciles declarations and reports health. The hub needs no routes for registration in the spoke, Contract editing or application settings. The shell supplies navigation. Analytics owns dashboards and Explorer owns each agent's source selection.

## Input mapping

Within **Contract**, [Inputs](../development/input-mapping.md) groups required and optional inputs by capability. Application authors supply a JSON manifest. The FDE imports it, provides local resources under **Resources**, assigns fields explicitly, checks a preview and reviews the whole revision. Applications without a manifest continue to use discovery.

Ontology evaluates the draft and resolves [named inputs](../../modules/ontology/README.md#named-application-inputs) on the application read path. Shipyard packages the services. Registration, assignment and application settings stay within the spoke.

## Repository and delivery

Keep the UI, API, registration storage and tests in the platform’s `modules/registrar/` directory. Include the hosted entry in the platform workspace. Use React, TypeScript, default shadcn components and Lucide in the UI. Test compatibility against versioned shell and Ontology interfaces. Registrar owns its database and keeps separate API and web image pins. Keep the integration small enough to test across repositories. A change to the Contract API must pass a test that loads, edits and saves a Contract through Registrar.

## First delivery

Start with manual registration, the application list, Overview and Contract editing for applications that discover data at runtime. Register Analytics and Explorer against the same publications. Share *Failures by site* with both and *Production plan* with Analytics alone. Verify the selections survive a reload, a rename and a release upgrade. Repeat registration with a fork and verify it starts empty.

The [Contract read workflow](../development/ontology-contract-consumption.md) connects the saved selection to product reads. Configure each backend once with the application ID from Overview. Verify that a Contract change affects the next discovery and direct read, including a saved run ID. Authentication, user identity and service identity remain deferred.
