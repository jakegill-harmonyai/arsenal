# Registrar

Register applications in a spoke, link an installation by name and version, and choose the published data each application should receive. The [design](../../docs/architecture/registrar.md) and [case study](../../docs/research/registrar.md) describe the registration workflow.

## Run in the shell

For a shared workspace, [install the platform through Shipyard](../../deploy/README.md). The local Shell serves [Registrar](http://workspace.localhost:8080/registrar) under Platform and routes to the spoke's API and database.

Use the same registration and Contract workflow on k3d and on other spokes. [Open Workspace](../shell/README.md#open-an-installed-workspace), then choose **Platform → Registrar**. For isolated development of Registrar itself, see [Develop separately](#develop-separately).

1. Open an existing registration or choose **Register application**. Use **New** before writing code, **Installed** to link a named installation and release, or **Fork** to record the parent release. A fork starts with no selections. Registration creates a stable ID and leaves the source files alone.
2. For the [factory example](https://github.com/jakegill-harmonyai/product-catalog/blob/main/README.md#install-the-data-applications), use separate registrations for Analytics and AI Search (`explorer`). Under **Contract → Resources**, provide `failures_by_site@1` to both applications. Provide `production_plan@1` to Analytics and exclude it from AI Search.
3. Preview each dataset, review the changes and save. Return to Applications and search for a resource to see its configured consumers. Reopen the registration to edit its installation or selections. A release change keeps the existing ID and Contract.
4. After installation, check the dataset picker in Analytics and the Sources panel in AI Search. Each shows only its own available datasets.

Use **Overview → Copy setting** to configure `ONTOLOGY_APPLICATION_ID` on the backend alongside `ONTOLOGY_URL`. For a Shipyard installation, supply the UUID as the [application-id setting](https://github.com/jakegill-harmonyai/product-catalog/blob/main/README.md#install-the-data-applications). The editor previews all published resources. Connected applications read their saved selections from Ontology. Changes apply on the next request. A changed or previously unrecorded definition requires review before the product can read it again. Row refreshes preserve selections.

Authentication, user identity and service identity remain deferred. The application ID selects a Contract and provides no proof of caller identity.

## Map application inputs

Open **Contract → Inputs** to import or paste the application author's `ApplicationRequirements` JSON. **Resources** controls which publications the application can discover directly. Each binding also needs a provided resource. A version change clears that capability's bindings for manual reassignment. Review includes removals, field changes and readiness before saving.

Registrar sends drafts to `POST /registrar/contracts/evaluate`. Ontology returns the normalized requirements and status of each input without changing the saved revision. Unknown fields, incompatible assignments and stale choices must be fixed or removed. An unassigned required input leaves its capability incomplete. Application search includes capability titles and input names.

## Develop separately

Run backend commands from `modules/registrar/apps/api/` and frontend commands from `modules/registrar/apps/web/` unless a command supplies its own path.

Use Python 3.13 with uv and a dedicated PostgreSQL database. Set `DATABASE_URL` to that database and `ONTOLOGY_URL` to the [Ontology API](../ontology/README.md) base URL, without the `/ontology` suffix. The service creates its registration table at startup. Use an Ontology build with the Contract routes. If Ontology is offline, registration remains available.

```sh
uv sync --locked
uv run --locked uvicorn src.main:app --host 127.0.0.1 --port 8017
```

In another terminal, run `npm ci` and `npm run dev` in `modules/registrar/apps/web/`. Open [standalone Registrar](http://127.0.0.1:5187) or [interactive API documentation](http://127.0.0.1:8017/docs). Set `REGISTRAR_API` to change the local proxy target.

## Data ownership

The [Registrar API](apps/api/openapi.json) exposes registrations at `/registrar/applications`. Update with the current revision. An installation name can link to one registration per spoke. Editing the release preserves the ID. The parent release is immutable.

Registrar verifies registration before forwarding Contract reads and saves to Ontology. Ontology persists the sole copy, checks that resources are published and requires both endpoint types for a provided link. A missing Contract returns JSON null. Revision zero creates it, including an explicitly empty one. A stale revision returns HTTP 409. Reload before applying the change again. Unavailable choices remain visible for removal.

## Verify changes

Set `TEST_DATABASE_URL` to a PostgreSQL test database where pytest can create isolated schemas. From `modules/registrar/apps/api/` run the following checks. Use `npm --prefix ../web ci` to install the web dependencies on a fresh checkout.

```sh
uv run --locked pytest -q
uv run --locked ruff check src tests
npm --prefix ../web run lint
npm --prefix ../web test
npm --prefix ../web run build
npm --prefix ../web run build:hosted
```

The hosted build uses the [Shell SDK](../shell/apps/sdk/). `make test-integration` at the repository root includes [the browser workflow](../../tests/integration/verify-registrar.mjs) in a disposable workspace. After API changes regenerate the schema and TypeScript types.

```sh
uv run --locked python -c 'import json; from src.main import app; print(json.dumps(app.openapi(), indent=2))' > openapi.json
npm --prefix ../web run generate:api
```
