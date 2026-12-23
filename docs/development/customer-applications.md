# A customer application repository

An FDE can fork Inspections for a customer or start from an empty repository. In this example Acme requires a quality lead to sign off before a failed lot can leave quarantine. The fork owns the approval rule and evidence. Other customers keep their own release and behavior.

```text
acme-inspections/
    apps/
        web/
        api/
    ontology/
        requirements/
        definitions/
        mappings/
        publications/
    deploy/
    tests/
    AGENTS.md
```

This is a recommended source layout for **one independently released application**. Create the directories as the work needs them. An existing project can integrate without adopting these names. A registration creates an application ID in the spoke. It does not create this tree.

## What belongs where

| Location | What the application team maintains | Acme example |
| --- | --- | --- |
| `apps/web/` | React screens, route definitions, hosted entry and cleanup. Use the [Shell interface](../../shell/sdk/index.ts). | A lot search, inspection form, review queue and durable link to a saved inspection. |
| `apps/api/` | Transaction validation, migrations, persistence and the adapter that reads the application's Ontology inputs. | Record the result and sign-off under an inspection ID. Reject a release without approval even if the UI is bypassed. |
| `ontology/requirements/` | The versioned `ApplicationRequirements` JSON that describes the inputs the workflow consumes. | Require an inspectable subject. A gauge and its relationship can be optional. See [the working requirements file](../../examples/inputs/inspection-tools.json). |
| `ontology/definitions/` | Proposed application-owned object, link or value types, their meanings, and compatibility expectations. Reference customer-owned types by name and version. | Describe an inspection finding and its stable identity. Reuse the customer's existing lot definition. |
| `ontology/mappings/` | Reviewed transformation logic and synthetic test cases that explain how committed facts become meaningful records. | Project one finding per failed check and join by stable lot reference. Count a failed inspection once even if two checks fail. |
| `ontology/publications/` | Output specifications, visibility rules, grain, units and checks for consumers. Keep the database migration implementing an output view with the API. | Specify a view of submitted results, exclude drafts and private notes, and document how corrections replace earlier values. |
| `deploy/` | The versioned application description, image and dependency references and example installation settings. | Bind the API to Ontology, a registration ID and the application database. Bind the frontend to Shell when hosted. |
| `tests/` | Scenario tests for the whole workflow and compatibility with the customer's selected inputs. | Save and reopen after restart, reject missing approval, retry a submission and confirm the published count stays correct. |
| `AGENTS.md` | The customer's terms, local invariants, relevant files, verification commands and ownership of changes. | Explain what “released” means, who approves a lot, and which test exercises a retried approval. |

## From a requirement to a working workflow

1. **Register the instance.** Use [Registrar](../../registrar/README.md) to register the application. For a fork, record the parent release and create a new instance with independent selections. Keep the registration UUID in installation configuration. It selects a Contract and does not authenticate the caller.
2. **Bind the inputs.** Import the [inspection requirements](../../examples/inputs/inspection-tools.json) in the Contract editor. In the example factory, bind `inspect.subject@2` to `ProductionLot` and map `ref` and `label`. Review and save. A binding to a different local type can satisfy the same requirement for another customer.
3. **Read through the backend.** Configure `ONTOLOGY_URL` and `ONTOLOGY_APPLICATION_ID`. Check `GET /applications/{application_id}/ontology/inputs`, then read the subject at `GET /applications/{application_id}/ontology/inputs/inspect.subject@2/objects/LOT-8000`. The optional tool traversal may remain unbound. See [named inputs](../../ontology/README.md#named-application-inputs).
4. **Commit the transaction.** The API checks Acme's approval rule and stores the inspection in its own database. A successful save must survive an unavailable downstream pipeline. The UI reopens by inspection ID.
5. **Expose the agreed facts.** An approved source can read a versioned view, land a snapshot in raw Iceberg and publish a derived dataset. Map the published result to a consuming application's own Contract. Trace one inspection through a refresh and verify that a retry cannot double-count it.

Steps 4 and 5 describe what the example team would implement. The platform ships a [browser-local Shell example](../../shell/web/examples/inspections/index.tsx), [input mapping walkthrough](../../examples/inputs/README.md) and [connector workflow](../../ontology/docs/connectors.md) separately. Acme is an illustration.

## Where configuration lives

The application owns its code and the requirements it declares. The spoke's Ontology owns the active definitions, pipeline revisions, published snapshots and saved application Contracts. Registrar owns registrations and edits Contracts over HTTP. Shipyard delivers the selected releases.

Only the requirements JSON above has a direct import workflow in Registrar. The other `ontology/` folders organize reviewable project material. The platform does not scan them, reconcile a Git checkout into a running spoke or install a customer's model during an application rollout. Apply changes through the supported Ontology workflows and review their effects on other consumers.

Keep credentials, customer rows, live Contract exports and environment-specific settings outside reusable source. Use synthetic records for examples. Product or platform engineers assess upstream changes, adapt them to a fork and own its tested release. The FDE validates the customer workflow. See [fork ownership](../architecture/vision.md#how-upstream-fixes-reach-a-fork).

## Give an agent the right context

Open this repository as the writable project. Make the platform documentation, SDKs and schemas matching the customer's installed versions available as reference material. Include the names and versions of the inputs the task uses, a small synthetic example and the acceptance test. For a missing input, check the registered instance, Contract readiness and publication before proposing changes to the platform.

A useful instruction for this example is “An inspection with two failed checks still counts as one failed inspection. Exercise the API directly, then verify a dashboard refresh against the same fixture.”
