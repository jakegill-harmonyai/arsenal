# Stage 4 · Ship a pipeline from VS Code to Analytics

An FDE opens a customer workspace, uses the Python management SDK and MCP to publish a new dataset, and makes it available to one registered application. A user builds a chart in the existing Analytics picker. The next source delivery updates the chart without an application release, a platform restart or a customer-specific adapter.

Start with [the editor setup](../../tools/mcp/README.md) and [the shift exception workflow](application-development.md#how-an-application-transaction-surfaces). Use `make test-developer` to run the [Python and MCP handoff](../../tests/integration/verify-developer.py) and [chart checks](../../tests/integration/verify-chart.mjs) on a disposable installation. The test uses synthetic data and an isolated PostgreSQL view. It records the IDs and source snapshot in its output and removes the test installation when finished.

## What we have

- The [Ontology API](../../modules/ontology/apps/api/openapi.json) already supports source registration, syncs, typed pipeline drafts, bindings, runs, publications and model changes. The [population tests](../../modules/ontology/apps/api/tests/api/test_population.py) publish a standalone report on an empty model.
- [Registrar](../../modules/registrar/README.md) registers each application instance. An FDE reviews and saves its Contract through Registrar. Ontology validates, stores and applies that Contract on each application read.
- Analytics and Explorer consume the [application SDK](../../modules/ontology/apps/sdk/application/README.md) from a versioned wheel in each product build. They discover selected publications without a sibling SDK checkout. The client also supports [named inputs](input-mapping.md), projected objects and links.
- The [generator](../../tools/clients/generate.py) reads both checked-in OpenAPI documents. Run `make generate-clients` after contract changes. `make test-clients` checks generation, installs the two SDKs separately and exercises all three packages together.
- The [management client](../../modules/ontology/apps/sdk/management/src/industrialize/ontology/management/client.py) exposes the service operations through `admin.ontology` and `admin.registrar`. The [FastMCP editor bridge](../../tools/mcp/src/industrialize/mcp/__init__.py) discovers the tools from both APIs and filters them by target and write mode. VS Code starts in inspection mode.
- The staging comparison reports differences in the managed plan and the objects, links, interfaces, value types and units it uses. It does not transfer instance IDs or apply changes. Validate new drafts and bindings against the target installation. The [staging tests](../../tests/developer/test_staging.py) use simulated endpoints.

## Three Python packages

| Distribution | Import | Responsibility |
| --- | --- | --- |
| `industrialize-ontology-management` | `industrialize.ontology.management` | FDE scripts discover resources, deliver files, write definitions and mappings, run pipelines and review changes. |
| `industrialize-mcp` | `industrialize.mcp` | VS Code stdio bridge for the two FastMCP services. Handle local files, cross-target comparison and human approval. |
| `industrialize-ontology-sdk` | `industrialize.ontology.sdk` | Read-only application client. Discover provided resources, resolve named inputs and read committed results inside the application's Contract. |

Use a shared `industrialize` namespace and independently versioned wheels. Generate the transport and request/response types from each service's checked-in OpenAPI document. Split operations by audience. Keep management methods and MCP dependencies out of the application wheel. Wrap generated calls with a small public Python interface for pagination, typed errors, polling and publication pins. Exercise binary uploads and Arrow responses against the actual API.

A script and an MCP tool must be able to resume the same draft or job by ID. The spoke owns drafts, revision history, execution and data. Python constructs a typed request. The installed worker executes the plan. No repository reconciliation, arbitrary Python execution, raw SQL tool or direct database access is needed.

## Where changes belong

FastAPI and FastMCP share the same typed handlers on the spoke. The service owns every operation. For example, [pipeline draft handlers](../../modules/ontology/apps/api/src/routes/ontology/pipeline.py) call the [pipeline service](../../modules/ontology/apps/api/src/services/ontology/pipeline/service.py) with the same draft, version and review token over either transport. The editor discovers the actual input schema from FastMCP. The Python SDK uses OpenAPI.

Registrar's [Contract service](../../modules/registrar/apps/api/src/services/contract.py) prepares a complete dataset selection, checks revisions and asks Ontology to evaluate the proposed inputs. Both `review_dataset` and `review_contract` are previews. Saving is a separate revision-checked operation. Ontology's [Contract view](../../modules/ontology/apps/api/src/services/ontology/contract/view.py) resolves an application's visible resources and named inputs in a single database snapshot for `inspect_application`.

Only a trusted development installation should enable `INDUSTRIALIZE_MCP_WRITES=1` on its APIs. The bridge requires `--write` and a positive response for each change. Direct clients of the services' `/mcp/` endpoints do not go through the editor's review. File tools read an explicitly selected local file once, confirm its digest and send those bytes through the existing binary HTTP endpoint.

## One target per application instance

The FDE configures named targets locally with the reachable Ontology and Registrar URLs. Start one MCP session for an explicit target. Show its name and endpoint on discovery and before each mutation. Changing target requires a new session and fresh review. Keep credentials and local configuration outside reusable repositories.

| Target | Intended use |
| --- | --- |
| `dev-local` | Author and exercise the whole workflow with synthetic data on a disposable installation. |
| `staging` | Rebind to approved staging sources and verify consumers against representative data. |
| `production` | Plan for inspection by default. Defer live writes until the platform enforces caller identity, permissions and audit. |

Use trusted development installations for this work. An MCP confirmation is a workflow check. The server still needs authorization before exposure across trust boundaries. A registration UUID selects a Contract and conveys no identity.

The application calls `Ontology()`. Its deployment supplies `ONTOLOGY_URL` and `ONTOLOGY_APPLICATION_ID` once, through Shipyard or equivalent local settings. A missing or invalid binding produces a configuration error. Never fall back to installation-wide reads. Applications have no environment selector. CLI sign-in and project selection are out of scope.

## First pipeline · Shift exceptions

A shift lead wants a count of submitted exceptions by status. Each source row describes the current state of one exception. The owning application retains private notes and drafts. Start with a synthetic CSV export of the same shape as the proposed PostgreSQL view `published.exceptions_v1`.

```csv
exception_no,state,shift_code
E1,open,A
E2," open ",A
E3,resolved,B
```

### 1. Deliver and inspect the source

In VS Code, inspect the target, existing connections, raw schemas, available runtimes and the Analytics registration. Use the management SDK to create or reuse a file connection, register a CSV resource and create a sync to `raw.shift_exceptions`. Upload the selected file with a request UUID, wait for the sync run and capture its checkpoint. Confirm the three columns through MCP. The upload tool takes an explicitly selected workspace file and returns a receipt. Transfer bytes directly to the upload API. Keep file contents out of prompts.

For an empty development target, save the CSV above as `exceptions.csv`. Configure the [target file](../../tools/mcp/targets.example.toml) before running the following script. If a resource already exists, inspect it before reusing it. Keep the upload UUID to reconcile an interrupted request.

```python
from pathlib import Path
from uuid import uuid4
from industrialize.ontology.management import Management

with Management("dev-local") as admin:
    api = admin.ontology
    api.create_connection({"name": "incoming"})
    api.register_resource({"name": "tickets", "format": "csv"}, name="incoming")
    api.append_sync({
        "name": "tickets", "connection": "incoming",
        "resource": "tickets", "destination": "raw.shift_exceptions",
    })
    request_id = uuid4()
    print(request_id)
    job = admin.upload("tickets", Path("exceptions.csv"), request_id=request_id)
    result = admin.wait_sync(job.id)
    print(job.id, result.status, result.output)
```

### 2. Write a pipeline in Python and continue in MCP

The spec follows the existing [typed pipeline schema](../../modules/ontology/apps/api/src/schemas/ontology/pipeline.py). A script creates the draft against its configured development target and hands the ID to the editor.

```python
from industrialize.ontology.management import Management

with Management(target="dev-local") as admin:
    draft = admin.pipelines.create_draft(
        name="shift_exceptions",
        inputs={"events": {
            "fields": {"exception_id": "string", "status": "string"},
            "key": ["exception_id"],
        }},
        steps=[
            {"id": "clean", "operation": "convert", "input": "events",
             "field": "status", "target": "string", "trim": True},
            {"id": "selected", "operation": "project", "input": "clean",
             "fields": ["exception_id", "status"]},
        ],
        output={"step": "selected", "key": ["exception_id"]},
    )
    print(draft.id, draft.version)
```

In VS Code, substitute the returned draft ID in a request like this one.

> Open pipeline draft 42 in dev-local. Check that it trims status and outputs one row per exception. Show the inferred fields, key, lineage and validation issues. Stop before finalizing.

The same workflow must also work in reverse. Create or edit a draft with MCP, then reload its current version and validate it from Python. The FDE reviews the intended output. Finalize with the validated draft version and review token. Record the returned immutable pipeline identifier, such as `shift_exceptions@1`. A new definition has no published rows yet.

### 3. Bind, test and publish

| FDE action | What the SDK and MCP must show |
| --- | --- |
| Map the logical input `events` to `raw.shift_exceptions` | Assign `exception_id ← exception_no` and `status ← state`. Preview both sides. Leave `shift_code` out of the output. |
| Validate and save the binding | Show type errors and source snapshots. Return the immutable binding ID. Let the deployment select a compatible runtime. |
| Submit a validation run | Explicitly send `kind="validation"`. Poll by ID. Show the output rows, unique key, normalized statuses and source pins. Current readers remain unchanged. |
| Approve a refresh | Submit `kind="refresh"` with a new request UUID. A refresh pins inputs again. Confirm the published run and actual snapshots, and flag any difference from validation. |
| Verify publication | Inspect the standalone dataset and its key. Confirm the unassigned Analytics instance cannot discover it yet. |

In the editor, ask for the following after reviewing the validated draft.

> Finalize the reviewed version. Use `get_binding_preview` and `get_binding_validation` with the assignments above. Show the source snapshot and any issues. After approval, save the binding and run validation. Compare the three output rows to the input. Stop before requesting a refresh.

Use `append_run` with a fresh request ID for the approved refresh. Poll `get_run` until it finishes. Compare the actual input pins against the validation run. Inspect the publication before offering it to a consumer.

This dataset needs no object type or model activation. For an object or link output, use a [separate model change](../../modules/ontology/docs/ontology-population.md#review-and-activate) against the active revision. Review candidate runs, affected applications, identities and policies before activating the exact selection. Keep the Ontology and Pipelines UIs read-only.

### 4. Provide the dataset to Analytics

Read the Analytics registration and its saved Contract through Registrar. Preview a change adding the published dataset and its definition fingerprint. Preserve existing selections, exclusions, requirements and bindings. Evaluate the draft, show the difference and save only after review with the expected revision. A concurrent edit requires a new review.

Use `review_dataset` with the registration UUID and versioned pipeline. Check the complete diff and capability evaluation. Pass the returned draft unchanged as the body to `save_contract`. Use `inspect_application` to verify the selected publication and run.

Query through the Analytics instance's scoped client, then open the actual Analytics picker in the shell. The user selects **Shift exceptions**, groups by status and counts rows. Save and reopen the chart. An independent Explorer registration without this selection must see neither the dataset in discovery nor its rows through a remembered run ID.

The application reads a user selection from its catalog. This example receives the dataset and dimension from the chart editor.

```python
from industrialize.ontology.sdk import Ontology

def count_by(selected_pipeline, dimension):
    with Ontology() as ontology:
        catalog = {item.pipeline: item for item in ontology.datasets()}
        if selected_pipeline not in catalog:
            raise LookupError("The selected publication is unavailable")
        selected = catalog[selected_pipeline]
        report = ontology.publication(selected.pipeline, run_id=selected.run_id)
        rows = report.query(
            group_by=[dimension],
            aggregates={"records": {"op": "count"}},
        )
        return selected.run_id, rows.complete()
```

Resolve a run once per dashboard view. Surface withdrawn references, missing snapshots and truncated results explicitly. Keep saved chart definitions for repair. The generic adapter must work with a second publication whose name and fields differ.

For business workflows, also expose `ontology.inputs.get_object("inspect.subject@2", ref=...)`, named link traversal and dataset queries by logical alias. Verify the same application against two different local types. Keep input compatibility separate from [operational readiness](../../modules/ontology/docs/readiness.md). A bound input can still contain stale data.

### 5. Verify the next delivery

| Check | Expected result |
| --- | --- |
| First publication | Two open, one resolved. Only `exception_id` and `status` appear in the output. |
| Resolve E2, upload the full replacement and refresh | One open, two resolved on reopening the dashboard. Three distinct IDs remain. The original pinned query still returns two open while retained and provided. |
| Retry after losing a response | Reuse the original request UUID and intent for the same operation. Recover the existing job. No duplicate publication or counts. |
| Duplicate an output key or fail a refresh | Show the failed run and keep the last successful publication readable. |
| Withdraw the selection | Discovery and direct reads change on the next request. Preserve the saved chart and other Contracts. |

Repeat against the [read-only PostgreSQL view](application-development.md#how-an-application-transaction-surfaces) of committed application facts, using an approved connection and a new binding. Keep the pipeline logic and Analytics image fixed. A failed sync must leave the source application's saved transaction intact.

## Delivery and verification

| Sprint | Work and exit test |
| --- | --- |
| 4.1 · Clients | Generate scoped read, management and Registrar clients. Test wheel installation together and separately outside the checkout. Verify JSON, file upload, Arrow and error handling against a disposable spoke. |
| 4.2 · VS Code | Configure a local MCP server over stdio for a named target. Inspect model, connections, schema, drafts, pipeline lineage, run history, readiness and application scope. Distinguish an unpublished result from an unassigned one. |
| 4.3 · Writes | Implement the source, pipeline, binding and execution workflow above in the management SDK. Expose the same operations in MCP. Resume Python work in VS Code and vice versa. Prove publication with a standalone dataset first. |
| 4.4 · Applications | Register or find an instance, evaluate and save a reviewed Contract, and verify scoped access. Build the chart with today's Analytics adapter. Keep Explorer excluded. |
| 4.5 · Application SDK | Migrate Analytics and Explorer from `shipyard-ontology-sdk` to the published namespace once. Preserve discovery, query, batch, Arrow, object and link behavior. Add named inputs. Remove sibling SDK build dependencies. Repeat the chart exercise with the released wheel and no dataset-specific code. |
| 4.6 · Review across environments | Compare a managed pipeline spec and required model shapes between development and staging. Propose a fresh target draft, resolve local dependencies and validate there. Review the target diff before finalization and publication. |
| 4.7 · End-to-end proof | Run the CSV and PostgreSQL cases, correction and failure checks through a disposable workspace. Prove a second engineer can resume an interrupted handoff from the spoke. Record the draft, finalized version, binding, source snapshot, published run, Contract revision and chart ID. |

## Management tools beyond the first publication

Use the [FDE workflows](../../modules/ontology/docs/fde-workflows.md) as acceptance cases.

| Area | Operations | Proof |
| --- | --- | --- |
| Model | Inspect revisions. Propose interfaces, Value Types, object properties, links and mappings. Validate, compare, activate, discard or restore. | Restore a prior mapping as a new revision after reviewing its consumers. Stale evidence blocks activation. |
| Sources | Discover approved SQL relations, register file resources, manage syncs and coverage, group full extracts and submit ordered batches. | Retry a delivery and trace the resulting publication back to its exact checkpoint. |
| Pipelines | List, create, resume, edit, validate, finalize and discard drafts. Inspect dependents before retirement. | A stale draft edit reports a conflict and preserves the other engineer's changes. |
| Operations | Preview refresh impact, review or pause schedules, inspect failures, cancel and replay. | Replay reproduces the retained result without publishing. A failed candidate leaves the current publication intact. |
| Applications | Register or find an instance, import requirements, map named inputs and diagnose missing resources. | An omitted optional input leaves the capability available. Withdrawing a required input affects only the dependent capability. |

## Review and recovery rules

- Tools return structured IDs, target, versions, issues and next available actions. Prefer metadata and bounded previews. Never return connection secrets or accept arbitrary service URLs from tool arguments.
- Separate draft edits, finalization, data delivery, publishing, activation and Contract saves. Show what will change and require explicit confirmation for live effects. Bind each review to the target and reviewed versions. Use server review tokens where available. On conflict, reload and compare. For an uncertain write without an idempotency key, reconcile state before retrying.
- A standalone refresh reads current snapshots again. If exact promotion of a validated dataset snapshot becomes necessary, that requires an API guarantee. Model change activation already has its own review protocol.
- Compare portable definitions, never copy environment IDs, bindings, Contracts, secrets, raw rows or publication pointers. Recreate dependencies through target APIs. Report missing target resources before writes. Shipyard delivers software separately.
- Run `make test-compatibility`, the affected Python package tests and `make test-integration`. Extend the disposable browser test to assert received values and run IDs. Exercise generated clients against supported installations without hardcoding a compute engine.

Scaling work stays in the backlog. Repository-managed ontology deployment, generated customer-specific classes, application write-back actions and editing data in the browser remain outside this stage.
