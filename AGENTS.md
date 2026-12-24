# Working in the platform

For a customer workflow, start with the [application layout](docs/development/customer-applications.md). Edit the customer's own project. Use this checkout as a version-matched reference unless the task changes a platform interface.

| Task | First read | Implementation or check |
| --- | --- | --- |
| New application or customer fork | [Application development](skills/application-development/SKILL.md) | [Registrar](modules/registrar/README.md) |
| Mount a frontend or debug routing | [Shell integration](skills/shell-integration/SKILL.md) | [Public TypeScript interface](modules/shell/apps/sdk/index.ts) |
| Supply or consume shared data | [Ontology integration](skills/ontology-integration/SKILL.md) | [Application inputs](modules/ontology/README.md#named-application-inputs) |
| Change the platform itself | [Repository decision](docs/decisions/0001-platform-repository.md) | [Verification targets](README.md#verification) |

## Module layout

Under `modules/shell/`, `modules/ontology/`, `modules/registrar/` or `modules/mcp/`, use `apps/api/` for Python, `apps/web/` for React and `apps/sdk/` for published interfaces where present. Run uv and npm from their respective package directories. Keep module commands and local Compose files at the module root. The repository root owns [the platform release](deploy/README.md), its Helm charts and `docker-bake.hcl`.

## Engineering rules

- Keep the runtimes independent. Write MCP tools by hand in [their service and domain](modules/mcp/README.md#tool-layout). Use the typed management SDK. `make generate-clients` updates SDKs only. Registrar talks to Ontology over HTTP. Shell hosts web releases using the public SDK. Keep business logic, customer names and product menus out of the host.
- Own each database in its module. Read published data through the instance's Contract. Preserve optimistic revisions and handle conflicts explicitly. A registration UUID provides no proof of identity.
- Change FastAPI source first. Regenerate the module's OpenAPI document and frontend types using its README, then run `make test-compatibility` and the affected module tests. Check old consumers when changing the wire format.
- Use the current module guides and executable tests for behavior. Plans and research describe future options too. Keep fixtures synthetic and real credentials out of source.
- Run integration checks against the disposable project. A shared spoke has retained state. Publishing artifacts, changing selections, seeding a shared installation and deploying a release are separate operator actions.
