# 0001 · Keep the extensibility platform together

Accepted for the initial platform source tree.

## Decision

Maintain Shell, Ontology, Registrar and MCP in one repository. Ship the four modules as [one Shipyard application](../../deploy/application.yaml). Each retains its build, toolchain, versioned images and data ownership. Shipyard has its own repository. Products and customer forks can be developed and released independently.

Platform engineers own the interfaces that let developers host applications, describe data needs, bind local resources and query published data. A single change can update an interface, its clients, documentation and a compatibility test. A shared commit does not require a simultaneous rollout.

## Module layout

The repository groups platform code under `modules/`. Each module groups its Python runtime, React frontend and optional public client in `apps/api/`, `apps/web/` and `apps/sdk/`. Tests, dependency locks and package-specific build inputs belong with the package. Keep module-wide commands, local Compose files and documentation at the module root. The repository root owns [image builds](../../docker-bake.hcl) and [deployment](../../deploy/README.md). One installation selects the entire platform. Shipyard upgrades individual Helm workloads in dependency order, so adjacent versions must work together. The directory structure is independent of the number of images. Shell ships one image. Ontology shares one Python image between the API and worker and builds its frontend separately.

## How changes cross modules

- **Shell** consumes release manifests, mounts trusted frontends and forwards requests. The hosted web builds consume only the public `modules/shell/apps/sdk/` directory from Shell. Domain routes and data selection stay in the application.
- **Ontology** manages versioned definitions, pipelines, publications and the authoritative Contract. Products access it through application-scoped HTTP calls. The Python SDK is an optional client.
- **Registrar** owns registrations. It evaluates and saves Contracts through Ontology's HTTP interface. It must work without importing the Ontology Python implementation or opening its database.
- **[MCP](../../modules/mcp/README.md)** calls the generated management clients over HTTP. Hand-written domain modules register tools explicitly. Tests check those tools against each service's OpenAPI access declarations. The workspace exposes a single editor endpoint.
- **Applications** own customer workflows and transactions. An application can contribute facts through an approved source. An independently maintained product can serve as a test consumer without becoming a build prerequisite for the platform.

For a new named input feature, change Ontology's public schema and test its behavior. Update the editor's wire models and generated types when needed. Check the oldest supported server and client, account for optional fields, then publish the required dependency range. A new data type alone should leave Shell untouched. For incompatible releases, support the existing interface during migration or reject the unsupported pairing explicitly.

## Why this shape

| Reference | Relevant evidence | Decision for this platform |
| --- | --- | --- |
| [Backstage backend plugins](https://backstage.io/docs/backend-system/architecture/plugins/) and [deployment options](https://backstage.io/docs/backend-system/building-backends/index/) | Core plugins in a shared source tree communicate over the network and can be grouped into separate deployments. The project [moved community plugins](https://backstage.io/blog/2024/04/19/community-plugins/) to give maintainers independent releases. | Co-locate platform capabilities and enforce public interfaces. Keep independently owned business products outside. |
| [Frappe applications](https://docs.frappe.io/framework/user/en/basics/apps) and [ERPNext](https://github.com/frappe/erpnext) | A reusable framework supports separately authored business applications. | The platform must work with zero business product checkouts. Applications here keep independent stores and runtimes. |
| [Odoo.sh workspaces](https://www.odoo.com/documentation/19.0/administration/odoo_sh/getting_started/online_editor.html) | A developer sees platform and customer sources side by side with separate ownership. | Give FDEs version-matched reference code alongside the writable customer project. |
| [Nextcloud external applications](https://docs.nextcloud.com/server/stable/developer_manual/exapp_development/development_overview/ExAppOverview.html) | An external application can contribute a navigation entry and serve its UI and backend through the host proxy. | Exercise real hosted images through the Shell proxy in integration tests. |
| [Foundry SuperRepo beta](https://www.palantir.com/docs/foundry/superrepo/overview) and [Ontology SDK](https://www.palantir.com/docs/foundry/ontology-sdk/overview) | An application's frontend, functions and domain declarations can evolve together. This describes the application developer experience. Palantir's internal source layout is unknown. | Keep application-owned requirements and proposed data changes with the customer workflow. Our live definitions and bindings remain in Ontology. |

## Tradeoffs and review

Separate repositories previously made multi-module changes span multiple reviews. A shared repository can hide an incompatible release if tests always run at the same revision. Compare the two OpenAPI descriptions, test actual hosted images, and retain the compatibility ranges and release pins for delivery. Revisit the arrangement if modules require separate source access, acquire unrelated owners or start forcing unrelated releases.

The [customer application layout](../development/customer-applications.md) describes the other side of this decision. No customer is required to fork this platform to implement an application.

## Source provenance

The initial source snapshot contains Shell, Ontology, Registrar and MCP. It also carries forward the relevant platform design and research from Shipyard and a read-only catalog verification script from the products checkout. The original repositories retain their Git histories. The following local revisions identify the inputs before restructuring.

| Source | Revision |
| --- | --- |
| shell | `2670cb150bf9` |
| ontology | `0754fc9e6b17` |
| developer | `663f955be0e1` |
| shipyard | `1a80c12e1a92` |
| products | `b50318887b07` |
