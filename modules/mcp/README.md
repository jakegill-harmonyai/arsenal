# Industrialize MCP

## Architecture

An engineer connects Codex or VS Code to one workspace URL. The same Shipyard application serves local development, staging and production. An MCP session belongs to one deployment. A tool cannot choose another deployment or supply an upstream URL.

```text
Editor → /mcp on Workspace → Industrialize MCP → generated management SDK
                                                  ├─ Ontology API → Ontology services
                                                  └─ Registrar API → Registrar services
```

The [workspace server](apps/api/src/server.py) uses [FastMCP composition](https://gofastmcp.com/docs/servers/composition) to mount Ontology and Registrar in the same process. Both share the same HTTP client lifecycle, deployment and confirmation policy. Mounting without namespaces keeps existing tool names stable.

The [OpenAPI generator](../../tools/clients/generate.py) owns the SDK types and HTTP methods. Engineers write the tool functions, descriptions and review prompts. Adding a service operation alone cannot expose it to an editor.

## Tool layout

Start in [tools/](apps/api/src/tools/). Each service package explicitly registers its domain modules. The module path becomes the tool's domain tag and MCP metadata, so an agent can match `ontology.pipelines` to [pipelines.py](apps/api/src/tools/ontology/pipelines.py).

| Location under `apps/api/src/` | Responsibility |
| --- | --- |
| [main.py](apps/api/src/main.py) | Read the deployment settings and expose Streamable HTTP. |
| [server.py](apps/api/src/server.py) | Own the shared lifespan, health check and mounted servers. |
| [registration.py](apps/api/src/registration.py) | Enforce access, ask for approval, wrap HTTP errors and preserve Python signatures. |
| [tools/workspace.py](apps/api/src/tools/workspace.py) | Inspect deployment identity and write policy. |
| [tools/ontology/](apps/api/src/tools/ontology/__init__.py) | Model and changes, connections, ingestion, sources, pipelines, bindings, runs and refresh. |
| [tools/registrar/](apps/api/src/tools/registrar/__init__.py) | Applications, contracts and published resources. |

## Connect

The [VS Code configuration](../../.vscode/mcp.json) connects to the local workspace. For Codex, use this entry in the trusted project's local `.codex/config.toml`. Git ignores that file.

```toml
[mcp_servers.industrialize]
url = "http://workspace.localhost:8080/mcp"
```

Start a new session and run `inspect_workspace` to verify the deployment name and write policy before working on a [pipeline](../../docs/development/ontology-sdk-and-mcp.md).

For a separate customer project, copy the editor configuration and set its URL to that project's workspace, keeping the `/mcp` path. Use one connection per deployment. If you prefer a user-level Codex registration outside this checkout, run the following with the appropriate workspace URL.

```sh
codex mcp add industrialize --url http://workspace.localhost:8080/mcp
codex mcp list
```

Remove an old user-level stdio registration with `codex mcp remove industrialize` before replacing it. This checkout needs no user-level registration.

## Example

To expose a write, annotate the [owning route](../ontology/apps/api/src/routes/ontology/pipeline.py).

```python
@router.post("/pipeline-drafts", status_code=201, openapi_extra={"x-mcp": {"access": "write"}})
def create_pipeline_draft(body: PipelineSpec, service: PipelineServiceDep) -> PipelineDraftRead:
    return service.create(body)
```

In [pipelines.py](apps/api/src/tools/ontology/pipelines.py), `api` is an `ontology.Client`. Both request and response models come from the management SDK.

```python
@registry.tool("write")
def create_pipeline_draft(*, body: ontology.PipelineSpec) -> ontology.PipelineDraftRead:
    """Start a draft from a typed pipeline specification."""
    return api.create_pipeline_draft(body=body)
```

The [registry](apps/api/src/registration.py) asks for confirmation before forwarding the request. A conflict returns the service status and message. Reload the draft before continuing. If the connection drops during a write, inspect the stored state before submitting again.

## Inspect types in VS Code

Run `uv sync --locked` in `modules/mcp/apps/api` and select its `.venv` as the Python interpreter. Hover over `register`, a tool name or the SDK method it calls. Go to Definition follows the editable SDK into the workspace. The Python return type describes the SDK result. MCP responses carry that result under `result` along with `target` and `operation`.

## Add a tool

1. Select an operation with `x-mcp.access` in the owning service. Use `inspect` for a GET, `check` for a non-mutating POST and `write` for a mutation. Update the service's OpenAPI contract and run `make generate-clients` if it changed.
2. Add the function to its domain's `register` function. Match the operation ID and parameter defaults, use SDK request and return types, and describe the task in the docstring. Register a new module explicitly in the service package. Keep validation and transactions in the API.
3. For a write that needs a richer confirmation, supply a read-only `review` callback next to the tool. [Contracts](apps/api/src/tools/registrar/contracts.py) use the existing SDK review operation.
4. Run `make test-mcp` to check the two service contracts, access policies, tool names and types. Run `make test-developer` for the disposable end-to-end workflow.

## Operating model

- Shell forwards the exact path to `SHELL_MCP_URL=http://mcp-api:8000/mcp`. The operator sets `MCP_TARGET`, `ONTOLOGY_URL` and `REGISTRAR_URL` on the MCP workload. The SDK uses the internal HTTP addresses. Keep the workspace on a trusted network until authorization is implemented in the services. MCP confirmation does not control direct HTTP access.
- Development and staging offer inspection and validation by default. Enable `INDUSTRIALIZE_MCP_WRITES=1` only on trusted installations. A write requires affirmative MCP elicitation. Declining or lacking elicitation support leaves the operation unsubmitted. Production is inspection only.
- Use a single MCP replica for interactive sessions. Reconnect after a rollout. Drafts, runs, publications and optimistic revisions remain in the services. Inspect a retained request before resuming a write after interruption.
- Send local file bytes through the existing management SDK or HTTP upload routes. The hosted server cannot read files from the editor. Compare deployments with the management SDK from an authorized workstation. A hosted session never reaches into another environment.
