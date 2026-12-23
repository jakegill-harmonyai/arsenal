# Does Foundry Developer Console have Contracts?

**Research note, 20 December 2026.** Foundry puts resource selection inside the application, as we do. Palantir’s [Developer Console overview](https://www.palantir.com/docs/foundry/developer-console/overview) and [application restrictions guide](https://www.palantir.com/docs/foundry/developer-console/application-restrictions) describe this workflow through SDK configuration and application restrictions. Neither documents an application resource or tab called **Contract**.

## What the developer configures

| Decision | Foundry | Our implementation |
| --- | --- | --- |
| Which application? | A [custom application](https://www.palantir.com/docs/foundry/developer-console/overview) includes an OAuth client and can include generated SDKs, documentation, metrics, a repository and hosting. | An [FDE registers an instance](../architecture/registrar.md#register-an-application) and configures its UUID on the backend. Identity remains deferred. |
| Which resources? | For a [restricted application](https://www.palantir.com/docs/foundry/developer-console/application-restrictions), selecting object types, interfaces, actions and functions under **Ontology SDK** affects resource restrictions and future SDKs. Platform dataset access uses projects and allowed operations under **Platform SDK**, subject to the user’s or service user’s permissions. | The [Contract editor](../../modules/registrar/apps/web/src/Contract.tsx) records provided and excluded datasets, object types and links. The [Ontology read service](../../modules/ontology/apps/api/src/services/ontology/contract/view.py) checks that selection and the approved definitions on each application request. |
| What happens on removal? | A developer can [remove a resource from the next SDK while preserving runtime access](https://www.palantir.com/docs/foundry/developer-console/permissions) for older clients during an upgrade. | [Withdrawal affects the next read](../../modules/ontology/apps/api/tests/api/test_application_reads.py), including requests for a previously saved run. |
| What must an installation supply? | [Marketplace Inputs](https://www.palantir.com/docs/foundry/marketplace/install-product) lists mandatory and optional inputs, maps them to local resources and shows downstream dependencies. | [Named inputs remain deferred](../development/ontology-contract-consumption.md#deferred). A saved selection alone cannot tell an FDE which missing resource would prevent an application from working. |

## A practical distinction

In the [factory example](../development/ontology-contract-consumption.md#workflow), Analytics receives two publications and AI Search receives one. If the equivalent Foundry datasets share a project, the project and dataset-read operation alone cannot express that difference. The FDE would also need to consider resource permissions or the project layout. That follows from [Foundry’s dataset access example](https://www.palantir.com/docs/foundry/developer-console/application-restrictions).

Palantir uses *contract* in another sense. An [Ontology interface](https://www.palantir.com/docs/foundry/api/ontologies-v2-resources/ontology-interfaces/ontology-interface-basics) defines what implementing object types have in common. [Data expectations](https://www.palantir.com/docs/foundry/maintaining-pipelines/define-data-expectations) check data quality during builds. Our **Contract** answers a different question. Which published resources does this application instance receive?
