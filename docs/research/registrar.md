# Registrar case study

**Research note, 20 December 2026.** How does a forward deployed engineer (FDE) take an installed product, customer fork or new idea to a working data read in one spoke?

**Recommendation.** Start at **Registrar → Applications**. Give an application instance one stable identity and one editable [Contract](../architecture/ontology.md#contracts). Let an FDE select published data, inspect an example, review changes and save before code or a deployment exists. Show separately whether the running application has made the same read using its own identity.

This scopes the [Registrar proposal](../architecture/registrar.md). The comparisons below describe documented workflows. The implementation choices that follow are proposals for our platform.

## How other platforms handle the workflow

### Palantir Foundry combines registration with a development starting point

**Start from scratch.** In [New application](https://www.palantir.com/docs/foundry/developer-console/create-application), the developer identifies the app, chooses a client-facing app or backend service, configures authentication and optionally selects an Ontology and entities for SDK generation. After review, the developer creates the app and generates a first SDK version. [Developer Console](https://www.palantir.com/docs/foundry/developer-console/overview) provides documentation and examples specific to the selected resources, alongside configuration, SDK versions and metrics.

**Install or adapt an existing product.** [Foundry Marketplace](https://www.palantir.com/docs/foundry/developer-console/marketplace-installation) creates the Developer Console resource and configures OAuth when installing a packaged application. A templated source installation can create a new repository linked to a new application. Environment parameters can be substituted. Ontology entity API names embedded in code can still break in a destination with different names. Foundry recommends interfaces for intentionally different types sharing a structure.

**Change what the app uses.** [Application restrictions](https://www.palantir.com/docs/foundry/developer-console/application-restrictions) distinguish resources from operations. Underlying caller permissions still apply. [Branching guidance](https://www.palantir.com/docs/foundry/developer-console/branching-integration) calls for reviewing old SDK resources before removal because another branch or version may depend on them.

**Takeaway.** Make the selected data useful immediately with a concrete example. Distinguish linking an installation from starting an independent fork. Review removals explicitly. Our discovery clients can read a revised selection without generating an application-specific SDK.

### C3 AI Studio distinguishes subscription, compatibility and permission

In [Create Application](https://docs.c3.ai/docs/platform/8.12/topic/studio-create-application), a developer chooses an environment and a package source, such as a new package, GitHub repository or built artifact, then configures dependencies and runtime options.

Data setup has a separate workflow. A provider [publishes a domain](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio-provider) containing selected Types or packages. The consumer's [Discover view](https://docs.c3.ai/docs/platform/8.11/topic/data-sharing-studio-consumer) displays **Subscribed** and **Has Access** separately. A subscription can exist while access is pending or denied. [My Subscriptions](https://docs.c3.ai/docs/platform/8.11/topic/data-sharing-studio-monitor-subscription) offers advisory package and schema checks for entity Types. [Runtime requests](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio) use the consuming application's identity. A [provider preview](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio-provider) uses the current user's permissions.

**Takeaway.** A working preview answers a different question from a successful application read. Show both in context. We can make that distinction without introducing domains, subscriptions or an approval queue.

### Snowflake Native Apps separates portable inputs from customer choices

A provider [declares a named reference](https://docs.snowflake.com/en/developer-guide/native-apps/requesting-refs) with an object type, requested privileges and whether multiple objects are allowed. With the relevant UI, the consumer opens [Apps → application → Settings → Permissions](https://docs.snowflake.com/en/developer-guide/native-apps/ui-consumer-granting-privs), chooses a local object for the request and saves. Code uses the reference name.

An association can be [removed individually](https://docs.snowflake.com/en/sql-reference/functions/system_remove_reference). Snowflake's [versioning guidance](https://docs.snowflake.com/en/developer-guide/native-apps/requesting-refs) requires a new reference name when changing the definition across versions, for example to request writes. Rebinding can invalidate dependent objects.

**Takeaway.** A future Inspections release can declare a required `subject` implementing `Inspectable@1`. An FDE can assign `ProductionLot` in one installation and another compatible type elsewhere. Keep the declaration in `ApplicationRequirements` and the local assignment in the Contract. On upgrade, show additional needs and retain previously approved scope until explicitly changed.

### Databricks Apps makes the execution identity visible

Developers [attach a resource](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/resources), select privileges for the app's service principal and reference it through a configuration key. [Removing a Unity Catalog table](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/tables) revokes the app's table grants while leaving the table available to others with access. [App and user authorization](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth) answer different questions about whose permissions apply.

**Takeaway.** Registrar should tell the FDE which identity a test used. Later, test withdrawal through the same path the product uses, including a direct read by a previously known ID.

### Three narrower precedents

| Design question | Evidence | Implication |
| --- | --- | --- |
| Can a fork reuse code safely? | [Atlassian Forge](https://developer.atlassian.com/platform/forge/cli-reference/register/) assigns a new ID when registering copied source. The prior registration remains separate, including its secrets and storage. | A fork records the parent release and starts with its own identity. Linking an existing instance must preserve its ID. |
| Where does the application live? | [Microsoft Entra](https://learn.microsoft.com/en-us/entra/identity-platform/app-objects-and-service-principals) distinguishes the application definition from a service principal in each tenant. | Keep the release portable and local access decisions in the spoke. Our instance can also precede the release. |
| Is a repository required to start? | Backstage provides [registration from existing metadata](https://backstage.io/docs/getting-started/register-a-component/) and [creation from a template](https://backstage.io/docs/getting-started/create-a-component/). The example template creates a repository and registers it. | Separate the two intentions in the UI. We can defer scaffolding and let an FDE define the data need before creating a repository. |

## Proposed FDE workflow

### 1. Find or register the instance

**Applications** is a searchable list of registrations in this spoke. Show name, owner, origin, linked release if known and anything that needs review. Opening a row lands on **Overview**. A single **Register application** action offers three paths. An FDE looking up *Production plan* should also be able to filter the list by resource to see which saved Contracts include it. Label these as configured consumers. Proving that a particular chart queried the data would require separate usage evidence.

| Starting point | FDE action | Result |
| --- | --- | --- |
| Installed application | Identify the local application and version, for example [Analytics](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/deploy/application.yaml). Confirm the owner. | Open the existing registration if already linked. Otherwise create one or attach the installation to an existing unlinked registration. |
| Customer fork | Record the exact parent release, a new name, owner and purpose. Review any portable requirements. | Create a separate registration with empty selections. Preserve the parent's Contract. Code changes and [upstream maintenance](../architecture/vision.md#how-upstream-fixes-reach-a-fork) follow the product workflow. |
| New application | Enter **Gauge Calibration**, its owner and purpose. | Issue a stable local ID. The FDE can design a Contract now and link a release later. A service without a frontend follows the same flow. |

The [hub API](https://github.com/jakegill-harmonyai/shipyard/blob/main/api/openapi.yaml) lists desired installations. The [installer](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md#current-limits) allows one installation per application name per spoke today. Start with an explicit local reference and label its origin as manually supplied. A claimed version is insufficient evidence that it is running. Do not query the hub or infer identity from shell routes. Preserve the ID across upgrades and require confirmation before associating a reinstallation with an old registration.

### 2. Define what this instance receives

**Overview** shows the stable ID, owner, purpose, origin, installation reference and a summary of the saved Contract. **Contract** is the only editor. Allow registration without a Contract. Distinguish that from an explicitly saved empty selection.

1. **Select.** Search across datasets, object types and link types. Inspect the schema, sample and lineage through [Ontology and Pipelines](../../modules/ontology/apps/web/README.md). Keep unrelated resources in the picker. Show declared inputs only when the product supplies them.
2. **Validate.** For Gauge Calibration, select `Gauge`, `ProductionLot` and `InspectedWith`. If one endpoint is missing, identify it and offer to add it explicitly. Validate resource existence and relationships. Claim semantic compatibility only against an actual declared requirement.
3. **Preview.** Follow `Gauge/G-MCH-C01-1` through `production_lots`. The [factory example](../../modules/ontology/docs/links.md) should return 60 distinct lots. Show the resource identifier, direction and a copyable read example using the [existing client](../../modules/ontology/apps/sdk/application/README.md#follow-a-link). Label whose context produced the result.
4. **Review and save.** Compare additions and removals with the last saved version. Show **Provided** and **Not provided**, distinguishing deliberate exclusions from missing resources. Ontology revalidates and persists the Contract for the instance ID. A failed save preserves the prior version. Detect conflicting edits before overwriting another FDE's selection.

### 3. Recognize and repair changes

Keep three questions visible within the same Contract.

| Question | Evidence in the first release | Later evidence |
| --- | --- | --- |
| What did we choose? | Saved selection and pending edits | Change history with an authenticated author |
| Does it still fit? | Resource exists, both link endpoints selected, preview outcome | Required and optional inputs, compatible interfaces and version changes |
| Can the application actually use it? | **Unverified** while caller authentication is absent | Last authenticated operation, identity, outcome and time for this Contract revision |

On a missing publication, retain its reference and offer **Replace** or **Remove**. Never substitute a similar name. A rename, software upgrade or newly published dataset cannot expand a selection. If Ontology is unreachable, report that the check could not run. An unavailable check is different from an empty Contract. Unlinking software leaves the identity intact. Retiring an identity must revoke access before deletion once credentials exist.

## Delivery sequence and acceptance

**First release — manual registration and data selection.** Deliver the list, three registration paths, Overview, Contract, preview, review and repair. The [Ontology API](../../modules/ontology/apps/api/openapi.json) already exposes definitions, publications and reads. It needs Contract retrieval, validation and persistence with conflict detection. Pipeline bindings configure data production and must remain separate. Registrar owns registration metadata. Ontology owns the saved Contract.

Prove the workflow with two registrations against one factory. Give Analytics and [Explorer](https://github.com/jakegill-harmonyai/product-catalog/blob/main/explorer/deploy/application.yaml) *Failures by site*. Select *Production plan* for Analytics alone. Reopen both Contracts with the hub unavailable, register a fork and verify it starts empty. Withdraw one selection, confirm the other Contract is unchanged and verify no deployment revision was needed. Filter Applications by *Production plan* and confirm the result tracks the saved selections. This test establishes configuration independence.

**Next — prove consumption.** [Analytics](https://github.com/jakegill-harmonyai/product-catalog/blob/main/analytics/apps/api/src/services/analytics/catalog/ontology.py) already discovers publications. [Explorer](https://github.com/jakegill-harmonyai/product-catalog/blob/main/explorer/apps/api/src/services/analytics/catalog/service.py) still uses its own semantic view catalog. Connecting Explorer and authenticating application callers are separate dependencies. The product backend calls Ontology directly with a verified identity. Ontology resolves the corresponding Contract. Test discovery, direct reads by known ID, queries, extracts and link traversal as each instance. Remove a selection and repeat the test with Registrar offline. Keep dashboard and agent settings in the respective products.

**Later — named inputs and developer tooling.** Use Inspections to prove the first versioned `ApplicationRequirements` and binding repair after an upgrade. Keep these distinct from Shipyard's [software installation inputs](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md#what-the-publisher-supplies). Add credential management, project generation and SDK tooling when their underlying services exist. Keep navigation in the [shell](../architecture/shell.md). [Shipyard](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/requirements.md#networking) delivers this service through the spoke agent and retains responsibility for deployment policy and workload health. Registration and data configuration stay inside the spoke.
