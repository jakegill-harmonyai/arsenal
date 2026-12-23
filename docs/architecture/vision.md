# Building one application from reusable features

**Generalization becomes an outcome of repeated forward deployment.** A forward-deployed engineer (FDE) should be able to start a custom application and deliberately overfit it to one customer's workflow. The [critical path](../development/application-development.md) starts with application registration in Registrar and a useful transaction in the application. When a suitable solution has already been published, the FDE can also reuse or fork it.

Consider two customers using Inspections. A paper mill requires a quality lead to sign off before a failed pump returns to service. A fleet operator requires a dispatcher to review a road test before releasing a vehicle. Each FDE can implement the exact rule locally. FDEs working across these deployments might recognize that both customers need to record who authorized a return to service and when. A product engineer can later package that shared behavior. The rules for granting that authorization can stay specific to each customer.

The shell, Registrar and Ontology Contracts are available locally. The [development plan](../development/application-development.md) separates the next work from the longer-term workflows below. Shipyard's [current requirements](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/requirements.md) cover the deployment platform.

## Who owns each change

| Responsibility | Owner | Scope |
|---|---|---|
| Deliver a customer workflow | FDE | Build or adapt the application around the customer's task and the data it needs. |
| Generalize repeated needs | FDE | Recognize patterns across deployments and use engineering judgment to decide which behavior can be shared and which should stay local. |
| Publish a reusable solution later | Product or platform engineer | Package and support a proven implementation when another deployment can use it. |
| Bring an upstream change into a fork | Product or platform engineer | Assess the impact on each affected fork, adapt the change where needed, and take responsibility for the tested release. |

Generalizing customer needs is an FDE skill. The platform helps an FDE build a working implementation and expose its data. When a shared product evolves, product or platform engineers decide where each change applies. FDEs do not pull or merge upstream changes into customer forks.

## The experience we want

A maintenance planner opens Asset Management and selects a pump. The planner chooses **View inspections** and lands on the inspection history for that pump. The selected site, user session and navigation stay in place. A colleague can open a direct link to the same view, subject to their own permissions.

The two features can come from different teams and ship independently. What makes them feel like one application is that they agree on the identity of the pump, the meaning of its properties and the actions the user can take.

## How the application runs

| System | Responsibility | Where it runs |
|---|---|---|
| Shipyard | Publish immutable releases, check dependencies, plan deployments and observe rollouts | Hub and spoke agent |
| Application shell | Present one workspace with navigation, session context, search, notifications and deep links | Customer environment |
| [Registrar](registrar.md) | Register application instances and edit their Contracts | Customer environment |
| Ontology service | Expose business objects, relationships and actions through versioned interfaces backed by customer data | Customer environment |

Shipyard can deliver the shell, Ontology and Registrar as platform products. The existing [Control Plane](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/plans/control-plane-ui.md) is where operators manage delivery. The shell is where customers do their daily work. A user opening an asset goes through the spoke gateway and local services. The hub stays out of that request path.

Product backends [query Ontology over HTTP per request](ontology.md#http-between-products-and-ontology) inside the spoke. Each product stores only the transactional state it needs and exposes selected committed facts for Ontology to read. Analytics and Explorer can share a run ID to reproduce an answer without replicating the underlying data.

Shipyard remains useful for applications that use neither the shell nor the ontology. Its deployment engine checks software versions and dependencies. An FDE edits [Contracts](ontology.md#contracts) in Registrar inside the spoke. Ontology stores them. Caller-specific enforcement remains deferred. Each application owns its workflow and private state.

**The customer owns the shared business model.** The spoke keeps the [definitions](ontology-metamodel.md#platform-managed-ontology) of Pump and Inspection, the relationship between them and mappings to the pipelines that supply their data. An FDE can [discover and change that model](../../modules/ontology/README.md#manage-the-ontology) from a fresh workstation without checking out a repository or redeploying the application. A product team can ship a reusable interface or pipeline template. The customer decides how to use it and when to adopt changes.

## Compute runtimes in the Catalog

A customer should be able to install a shared compute runtime through the Catalog. The data layer binds pipelines to compatible runtimes and manages individual runs inside the spoke. Python is the language of the ontology service. Each pipeline declares which local or distributed runtimes it supports.

For example, a fleet operator might use DuckDB for routine reporting and Spark for a historical rebuild. Both runs must agree on what each measure counts. A pipeline written specifically for PySpark can declare that requirement. An FDE should see which runtimes a feature can reuse and what additional installation it requires. See [runtime selection and execution](../research/ontology-runtime.md#compute-runtimes-in-the-catalog).

## A feature in the Catalog

An FDE should be able to select **Inspections** once and see its workloads and deployment requirements. A feature release groups existing [Catalog products](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/catalog.md) into a tested combination. Its frontend and API keep their own versions, images and rollout health. Shared services can satisfy multiple features.

Shipyard implements this grouping as an [application release](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md). The [platform release](../../deploy/README.md) uses the same mechanism for Shell, Ontology and Registrar. Business applications select their own versions and bind to the installed platform through service, setting and Secret inputs. The FDE maps data requirements separately in Registrar. Fork provenance remains future work.

An illustrative feature manifest might look like this. The fields describe the proposed contract and are outside today's `hubctl` schema.

```yaml
name: inspections
version: "1.4.0"
frontend:
  product: inspections-web
  version: "1.4.0"
backend:
  product: inspections-api
  version: "1.3.2"
navigation:
  label: Inspections
  icon: ClipboardCheck
  route: /inspections
requires:
  shell: ">= 1.2, < 2"
  ontology-api: ">= 0.3.0, < 0.4.0"
  infrastructure:
    postgres: ">= 17, < 19"
```

Shipyard already [checks product version constraints](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/deployment-policy.md) and [gates promotion on observed health](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/release-channels.md). A healthy deployment can still need data configuration. The application shows which capabilities are ready and identifies any missing inputs.

## Customer forks in the Catalog

The [Catalog](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/catalog.md) lists software releases available for delivery. The planned [Marketplace](registrar.md#catalog-and-marketplace) will let FDEs discover reusable solutions in the spoke. An FDE can install a published feature unchanged, or use a specific release as the starting point for a customer product. A fork gets its own product identity, versions and release channels. The Catalog records the exact parent release, the responsible team and who may discover and use the fork.

| Feature release | Frontend | API |
|---|---|---|
| `inspections@1.4.0` | `inspections-web@1.4.0` | `inspections-api@1.3.2` |
| `mill-inspections@1.0.0` | `mill-inspections-web@1.0.0` | `mill-inspections-api@1.0.0` |

The mill fork starts from `inspections@1.4.0`. Its frontend collects the quality lead's sign-off and its API enforces the rule even if someone bypasses the UI. It still uses the shared shell, Asset Management and ontology interfaces. A customer who needs only a different screen can fork the frontend and keep the existing API pinned.

**Lineage records where the code came from.** It grants no permission to access another customer's work and creates no subscription to the parent's releases. A customer fork can remain independent for its entire lifetime.

## How upstream fixes reach a fork

Suppose a shared API fix prevents a retried request from closing an inspection twice. The patch also changes when the API marks an inspection complete. Applying it directly to the mill fork could let an inspection close before the quality lead signs off.

1. A product or platform engineer uses Catalog lineage and component versions to identify potentially affected forks. They inspect each implementation and decide whether the fix applies.
2. For the mill, the engineer adapts the retry handling and runs both the shared regression test and the mill's sign-off tests. [Application CI](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/ci.md#from-products-to-a-reusable-feature) publishes a new immutable release of the fork after review.
3. The FDE validates the customer workflow against that release. Deployment follows the spoke's normal declaration and approval process.

Shipyard should show engineers which forks need review and which release contains the fix. Publishing the parent release leaves every fork and running installation unchanged.

## How the shell composes the application

Start with route-based microfrontends. Each trusted frontend image serves a versioned JavaScript entry point through the spoke gateway. A local manifest tells the shell which features are active, which routes they own and which entries the current user can see. The shell builds its sidebar from that manifest and loads a feature when the user opens its route.

Use a small, versioned frontend SDK for navigation, object references, session context and API access. Standardize first-party features on React, TypeScript, shadcn components and Lucide icons. Features should be able to link to another view using an object ID without importing another team's components or sharing private application state.

Only approved modules should execute inside the shell. Each API must enforce permissions on every request, including direct links. A failed module should leave the rest of the workspace usable.

During an upgrade, keep the current route active until the new API is ready and the new frontend is compatible. Account for users with an older page still open. Removing a feature withdraws its navigation and routes while preserving services that other features still require.

## Reusing application requirements

A product team can publish `ApplicationRequirements` describing the interfaces a feature relies on. Each customer uses a `Contract` to bind those inputs to local resources. For example, two customers could implement `Asset` as follows.

| Requirement | Manufacturer | Fleet operator |
|---|---|---|
| Stable asset ID | ERP equipment number | Vehicle ID |
| Display name | Equipment description | Fleet label |
| Relationship to `Site` | Assigned plant | Home depot |
| Authorized action | Submit maintenance request | Open service ticket |

The requirements must define meaning as well as shape. A vehicle's current GPS location cannot satisfy a requirement for its assigned depot. Define identity, units, nullability, relationship cardinality, supported actions, authorization rules and freshness where the workflow depends on them. Validate mappings with representative records and expected outcomes.

Feature services retain their own business logic and private state. Inspections owns checklists, drafts and inspection results. Asset Management and Inspections both reference the same asset ID. A change to a shared object goes through an authorized action with a defined owner. Neither service reads the other's private tables.

## The FDE workflow

The [application development plan](../development/application-development.md) maps the dependencies for creating customer value.

1. Start with a customer task. Initialize the application instance by registering it in [Registrar](registrar.md). Its source can exist before or after registration.
2. Implement the task using React and the application's choice of backend runtime. The [products repository](https://github.com/jakegill-harmonyai/product-catalog) provides optional conventions. A user can save a record and reopen it after a restart.
3. When the task needs existing business data, declare its inputs and bind them to published resources through the registered application's Contract. This can proceed alongside application development.
4. Decide which committed facts another workflow needs. Expose a versioned output, land it in raw Iceberg and map it to a publication. Give the consuming application access through its own Contract.
5. Preview the workflow in the shell. The application owns its business rules and private state. The FDE can change a Contract independently of a deployment revision.

Reusable application publication and discovery come later. The customer maintenance and formal requirements validation workflows are deferred until a useful implementation exists.

## First proof of reuse

This later exercise depends on the ability to create and run a customer application.

Deploy Asset Management and Inspections against two different source schemas. First prove that the same releases work where the workflows agree. Then prove that one customer can diverge safely.

- Install Inspections after Asset Management. Its sidebar entry appears without rebuilding the shell.
- Open a pump in Asset Management and follow its link to Inspections. Verify the same asset identity and enforce permissions on a direct visit.
- Break the site mapping in the second environment. Verify that the affected feature explains the missing link. Restore the mapping without redeploying either application.
- Introduce the mill fork in one environment. Verify that its API rejects closure without sign-off and the other customer still runs the original release.
- Publish the shared retry fix. Verify that the fork stays pinned. Have a product or platform engineer adapt the fix and release a new mill version. Confirm that retries are safe and sign-off is still required.
- Upgrade Inspections independently, then remove it. Asset Management continues working and retains access to shared data.

## Design references

Foundry offers useful precedents for each layer. [Carbon workspaces](https://www.palantir.com/docs/foundry/carbon/workspaces-overview) organize applications around user workflows. [Ontology interfaces](https://www.palantir.com/docs/foundry/interfaces/interface-overview) let distinct object types satisfy a common contract. [Marketplace installation](https://www.palantir.com/docs/foundry/marketplace/install-product) gives the installer an explicit step for mapping product inputs to local resources.
