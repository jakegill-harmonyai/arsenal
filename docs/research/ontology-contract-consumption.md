# What happens when an application reads data after its Contract changes?

**Research note, 20 December 2026.** The [mapping study](ontology-application-mapping.md) covers how an implementer selects data. The harder test comes after setup. An FDE withdraws *Production plan* from Explorer while Analytics still needs it. Explorer already knows the publication ID and has a running client. What determines whether its next read succeeds?

## Palantir Foundry

**Configure a restricted application.** In [Developer Console](https://www.palantir.com/docs/foundry/developer-console/application-restrictions), a developer selects object types, interfaces, actions and functions under **Ontology SDK**. Those choices affect both the application’s permitted resources and future generated SDKs. For a platform dataset, Foundry’s example requires the containing project and a dataset read operation under **Platform SDK**. The project can contain many datasets.

**Choose whose permissions apply.** [Foundry’s permissions guide](https://www.palantir.com/docs/foundry/developer-console/permissions) requires client-facing applications to use the signed-in user through the authorization code flow. A backend can use client credentials with a generated service user. For a restricted client, [Foundry intersects](https://www.palantir.com/docs/foundry/developer-console/application-restrictions) the principal’s permissions with the application’s restrictions. Requested OAuth scopes can further narrow operations.

**Withdraw deliberately.** When removing a resource from the SDK, the developer can [retain runtime access for older clients](https://www.palantir.com/docs/foundry/developer-console/permissions) until they upgrade. Testing the generated client alone would miss that retained access.

## C3 AI Studio 8.12

**Grant a consumer access to a domain.** For applications in the [same cluster](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio), a provider publishes selected types or packages. A consumer admin discovers the domain and requests access. In the [manual approval workflow](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio-provider), the provider reviews the requesting application, domain and requested mode under **Access Management** and approves or denies the request.

**Check the path the read takes.** [C3 routes subscribed entity requests](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio) to the provider’s data layer and evaluates the consumer application’s authenticated runtime identity. This workflow grants access at application level. Under [Apps with Access](https://docs.c3.ai/docs/platform/8.12/topic/data-sharing-studio-provider), revoking one domain leaves other domains and separate role grants intact. This evidence covers domain sharing within a cluster. It establishes neither per-person filtering nor a revocation deadline.

## Databricks Apps

**Give each installation its own identity.** Databricks [creates a service principal for each app instance](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth). The principal survives redeployments and is deleted with the app. An operator grants access to that principal. For an app that reads a table through a SQL warehouse, the principal needs access to both resources.

**Choose the unit of access.** With [app authorization](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth), users share the app’s rights. Delegated authorization lets the app act on behalf of an individual. A per-instance Contract alone cannot differentiate two people using Analytics.

## Snowflake Native Apps

**Bind a named input.** A provider [declares a reference](https://docs.snowflake.com/en/developer-guide/native-apps/requesting-refs) with an object type, privileges and registration callback. In [Snowsight](https://docs.snowflake.com/en/developer-guide/native-apps/ui-consumer-granting-privs), the consumer opens the installed app’s **Settings → Permissions → Object access privileges**, chooses **Add → Select Data**, selects a local object and saves.

**Limit what a binding covers.** A [named reference](https://docs.snowflake.com/en/developer-guide/native-apps/consumer-guide-access) covers the selected object. Creating another object in that database leaves the reference unchanged. A database role grant can cover future objects.

**Verify and remove the binding.** The app [queries the reference by name](https://docs.snowflake.com/en/developer-guide/native-apps/requesting-refs). The owner can inspect the bound database, schema, object and requested privileges with [SHOW REFERENCES](https://docs.snowflake.com/en/sql-reference/sql/show-references). An app procedure can [remove one association](https://docs.snowflake.com/en/sql-reference/functions/system_remove_reference). The consumer manages [account-level grants](https://docs.snowflake.com/en/developer-guide/native-apps/ui-consumer-granting-privs) separately.

## Implications for the spoke

C3 provides the closest precedent for provider-side decisions. Databricks illustrates why service identity belongs to a particular application instance across redeployments. Foundry shows why the test must use an existing client. Snowflake’s named references fit a later product that requires a particular input, such as an inspectable subject. Analytics can already discover a set of interchangeable datasets.

Use the [existing Contract](../architecture/ontology.md#contracts) for discovery and direct reads. The [implementation plan](../development/ontology-contract-consumption.md) uses the application ID from Registrar to select the saved Contract for each product backend.

For the acceptance test, keep both clients running. Add *Production plan* to Explorer, preview a result and withdraw the dataset. Repeat discovery, query, batch and extract with the saved ID. Verify that Analytics still reads the same publication. The test covers future reads. Previously copied results remain a separate consideration.
