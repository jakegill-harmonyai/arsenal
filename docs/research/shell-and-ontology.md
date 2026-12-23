# Shell and Ontology in application deployments

A workspace can understand how to hand a selection to another application while leaving the application responsible for querying the data. Foundry makes this explicit in [Carbon navigation](https://www.palantir.com/docs/foundry/carbon/modules-navigation). C3 puts more of the interface in each [React application](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/c3-front-end-architecture).

## Foundry

- **Discovery and composition.** The [Applications Portal](https://www.palantir.com/docs/foundry/app-building/curating-apps) lists promoted apps and supports sidebar pins. A [Carbon workspace](https://www.palantir.com/docs/foundry/carbon/workspaces-overview) curates modules, menus and Ontology search for a workflow. [Workspace access](https://www.palantir.com/docs/foundry/carbon/permissions-configure) grants no automatic rights to the underlying modules or objects.
- **Navigation.** A source module exposes a selection and a destination declares which objects or sets it accepts. Selecting aircraft in Object Explorer can open a Quiver analysis scoped to those aircraft. The [same navigation mechanism](https://www.palantir.com/docs/foundry/carbon/modules-navigation) works outside Carbon using browser tabs.
- **Data access.** [Workshop](https://www.palantir.com/docs/foundry/workshop/ontology-interfaces) can query across object types implementing a shared interface. [Developer Console](https://www.palantir.com/docs/foundry/developer-console/overview) supports a generated SDK and an authorization client even when a custom app runs outside Foundry.
- **Deployment.** A [Carbon workspace can ship in a Marketplace product](https://www.palantir.com/docs/foundry/carbon/marketplace-carbon-workspace), subject to module restrictions. [Marketplace installation](https://www.palantir.com/docs/foundry/marketplace/install-product) can bind object and link inputs to an existing core Ontology installation and leave its version unchanged.

## C3 AI 8.12

The [Type System](https://docs.c3.ai/docs/platform/8.12/topic/ts-overview) models data and relationships. [Versioned packages](https://docs.c3.ai/docs/platform/8.12/topic/how-c3-applications-are-structured) let applications share model Types and logic while keeping UI code in separate packages.

[C3’s React architecture](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/c3-front-end-architecture) assigns hosting to `UiService` and routing to each application. The platform authenticates same-origin requests and generates APIs from Types and methods. C3 recommends shared npm components and application template forks as it retires SDL’s compiled page injection. This is a partial match for Shell’s hosting role. It leaves cross-product navigation design to the application team.

### What C3 says about retiring SDL

C3 [already rendered SDL metadata with React](https://docs.c3.ai/docs/uiInfrastructureReact/8.9/topic/ui-infrastructure-react-overview). Its [8.12 architecture guide](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/c3-front-end-architecture) explicitly values freedom from framework lock-in. The [migration guidance](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/building-a-front-end-with-react) leaves upgrades to each application team. [C3 Code](https://docs.c3.ai/docs/genesis/8.12/topic/c3code-faq) requires the React versions of older SDL applications before it can extend them.

Earlier [release notes](https://docs.c3.ai/docs/platform/8.9/topic/release-notes) describe bundler memory costs and unexpected global styling. [Federation guidance](https://docs.c3.ai/docs/uiInfrastructure/8.10/topic/federated-component) describes a parent router intercepting child routes. The sources do not establish these as causes of retirement.

**Implication for Shipyard.** Keep the boundary at mounting a whole product on a registered route. Let FDEs customize pages in a source fork. Keep internal widgets, state and layout out of the Shell manifest.

## Recommendation for Shipyard

Keep the [Shell mount contract](../../modules/shell/apps/sdk/index.ts) independent of the [Ontology publication client](../../modules/ontology/apps/sdk/application/README.md). Use [Registrar](../../modules/registrar/README.md) to map each application’s inputs. Select a Shell binding in the [Shipyard installation](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md) to register its routes. Make the Ontology editor an optional navigation entry while preserving API access for dependent products.

For an Analytics to Explorer handoff, pass a publication ID such as `failures_by_site@1`, a run ID and filters. Explorer should resolve the customer from its own authenticated context, check permissions and load the same snapshot. Shell should only route the selection. The [SDK example](../../modules/ontology/apps/sdk/application/README.md#one-dashboard-and-a-follow-up-analysis) already supports pinned reads. Authorization remains deferred.
