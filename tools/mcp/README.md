# Industrialize in VS Code

Use a trusted development installation. Open Platform Core as the workspace folder. With Python 3.11 or later and uv, run these commands from the repository root.

```sh
uv venv tools/mcp/.venv
uv pip install --python tools/mcp/.venv/bin/python modules/ontology/apps/sdk/application modules/ontology/apps/sdk/management tools/mcp
```

The [VS Code configuration](../../.vscode/mcp.json) starts a read-only stdio server on the local workspace. Use **MCP: List Servers** in VS Code to start Industrialize. Ask it to inspect the workspace, list registered applications and inspect a pipeline. The local FastMCP bridge discovers the tools offered by both services at startup, including step previews when the installed Ontology supports them. Both configured API URLs must serve `/mcp/`. Restart the bridge after a service upgrade. The same environment runs Python scripts with `tools/mcp/.venv/bin/python`.

## Service tools

Ontology and Registrar mount FastMCP at `/mcp/` under each API base URL. The [pipeline handlers](../../modules/ontology/apps/api/src/routes/ontology/pipeline.py) and [Contract handlers](../../modules/registrar/apps/api/src/routes/applications/router.py) share one typed function between FastAPI and FastMCP. Both inject request-scoped services. Put business rules, database work and validations in the service. Mark a handler with `@inspect_tool`, `@check_tool` or `@write_tool` to expose it. Undecorated HTTP operations stay private to HTTP.

Both services omit write tools by default. On a trusted development installation, set `INDUSTRIALIZE_MCP_WRITES=1` on the API containers and restart them to offer authoring. Keep this setting off in production. Direct HTTP MCP clients bypass the VS Code confirmation step. Restrict network access to trusted callers until platform authorization is available.

## Authoring

Copy [targets.example.toml](targets.example.toml) outside the repository to `~/.config/industrialize/targets.toml` and set the two service URLs for each target. Use sections named `targets.dev-local`, `targets.staging` or `targets.production`. Change the launch arguments in your private VS Code configuration to use your own path. Both Python and MCP also honor `INDUSTRIALIZE_CONFIG` when no explicit path is given.

```json
["--target", "dev-local", "--write", "--file", "/absolute/path/to/exceptions.csv"]
```

Start a new session when changing target or file list. Repeat `--file` for each uniquely named regular file. Select the basename in `upload_sync_file`. The tool sends bytes directly to Ontology, up to 32 MiB. Review the target, action and file digest. The editor bridge also requires `--write` and an affirmative MCP elicitation response for each change. Clients without elicitation support can inspect the target. Production is inspection only. These checks do not provide platform authorization.

Follow [Shift exceptions](../../docs/development/ontology-sdk-and-mcp.md) or the [executable workflow](../../tests/integration/verify-developer.py). A draft created by Python is immediately available to `get_pipeline_draft`. Read its version before editing. Validate and review the result before finalizing. Record the returned IDs and request UUIDs to resume after interruption. The spoke owns the draft, job and publication.

```python
from industrialize.ontology.management import Management

with Management("dev-local") as admin:
    for draft in admin.ontology.get_pipeline_drafts():
        print(draft.id, draft.version, draft.spec.name)
    print(admin.registrar.list_applications())
```

The generated clients are available as `admin.ontology` and `admin.registrar`. Use `admin.pipelines` for authoring and polling. After a successful refresh, `admin.review_dataset(application_id, pipeline)` returns the evaluated Contract draft and diff. Save separately using Registrar with the expected revision. After a conflict, reload before reviewing again.

For staging, run `stage.compare_pipeline(dev, pipeline)` with separate management clients or call `compare_pipeline` on a staging MCP session. Inspect the spec diff, missing dependencies and model diff. Recreate missing definitions through reviewed model changes. Create a new staging draft from the spec, validate there, and supply staging sources and bindings. The comparison never applies changes.

## Verification

Run `make generate-clients` after changing either checked-in OpenAPI contract. Run `make test-clients` for generation, wheel and client checks. Run `make test-developer` for the disposable Docker workspace, MCP session, CSV and SQL deliveries and saved Analytics report. It needs Docker, Chrome, Node and the Analytics and Explorer checkouts selected by the root Makefile.
