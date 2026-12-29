# Platform

Shell hosts applications. Ontology supplies shared data. Registrar registers applications and binds their inputs. MCP exposes reviewed management operations to editors. Shipyard delivers the four modules as one versioned application. Each workload keeps its own image and configuration.

**Building a customer application?** Start with the [Acme Inspections repository layout](docs/development/customer-applications.md) and [input mapping guide](docs/development/input-mapping.md). The [architecture decision](docs/decisions/0001-platform-repository.md) explains the repository split and its precedents.

| Directory | Responsibility | Start here |
| --- | --- | --- |
| [modules/shell/](modules/shell/README.md) | Starlette host, navigation, routing, web module lifecycle and proxy | [Hosting SDK](modules/shell/apps/sdk/index.ts) |
| [modules/ontology/](modules/ontology/README.md) | FastAPI, Iceberg pipelines, data definitions, Contracts and application reads | [HTTP schema](modules/ontology/apps/api/openapi.json) · [Python client](modules/ontology/apps/sdk/application/README.md) |
| [modules/registrar/](modules/registrar/README.md) | Application registrations, previews and Contract editor | [HTTP schema](modules/registrar/apps/api/openapi.json) · [Ontology adapter](modules/registrar/apps/api/src/services/ontology.py) |
| [deploy/](deploy/README.md) | Platform release, Helm charts, installation example and release history | [Shipyard application](deploy/application.yaml) |
| [modules/mcp/](modules/mcp/README.md) | Hosted FastMCP endpoint for editors | [Connect](modules/mcp/README.md#connect) |
| [tools/](tools/) | OpenAPI client generation | [Generator](tools/clients/generate.py) · [Publish a pipeline](docs/development/ontology-sdk-and-mcp.md) |
| [tests/](tests/) | Public interface compatibility and disposable multi-module tests | [Integration runner](tests/integration/run.sh) |

## Module layout

Platform source lives in `modules/`. Each module follows the same `apps/` layout as a product. Start in the module that owns the change.

| Path inside a module | Contents |
| --- | --- |
| `apps/api/` | Python source, tests, uv lockfile and API-specific files. Ontology also runs its worker from this package. |
| `apps/web/` | React host or hosted frontend, tests and npm lockfile. |
| `apps/sdk/` | Public interfaces. Shell provides the TypeScript hosting SDK. Ontology packages its Python SDKs separately. |
| [`apps/sdk/application/`](modules/ontology/apps/sdk/application/README.md) | Applications read published data through their Contract. |
| [`apps/sdk/management/`](modules/ontology/apps/sdk/management/) | FDEs configure Ontology, run pipelines and manage application Contracts through Registrar. |
| [`apps/sdk/pipelines/`](modules/ontology/apps/sdk/pipelines/README.md) | FDEs write pipelines in Python with typed Polars transforms. |

Run Docker Bake from the repository root. Run module-specific Compose and Make commands from the module root. Run uv in `apps/api/` and npm in `apps/web/`. Ontology and Registrar build separate images from those directories. Shell builds a single image from its [module Dockerfile](modules/shell/Dockerfile).

## Run locally

From this directory, run `make -C modules/shell run` with uv, Python 3.13, Node 24 and npm. Open [the example workspace](http://127.0.0.1:5390/). Its example modules store synthetic records in the browser. It needs no product checkout or running cluster.

For a connected environment see [Ontology](modules/ontology/README.md#run-the-service-locally) and [Registrar](modules/registrar/README.md#develop-separately). Their guides specify the working directory for each command. Each has its own Python 3.13 environment managed by uv, PostgreSQL database and web dependency lockfile.

To inspect an existing installation, follow [the workspace guide](modules/shell/README.md#open-an-installed-workspace). `make -C modules/shell workspace` forwards to the selected Kubernetes service. It does not deploy or seed data.

## Verification

Run these commands from the repository root. The standalone checks require no external product sources.

| Command | Coverage |
| --- | --- |
| `make test-compatibility` | Python standard library checks for public schemas, hosted routes, release pins and local documentation links. |
| `make test` | Compatibility checks, Shell proxy and Chrome checks, Python tests, web tests, lint, standalone and hosted builds. For database coverage use `TEST_DATABASE_URL` pointing at disposable PostgreSQL. |
| `make test-mcp` | Verify tool access, signature parity, error propagation and write confirmations. |
| `make test-clients` | Check OpenAPI generation and exercise the installed Python wheels in isolated environments. |
| `make test-developer` | Run the client and product checks, then use Python and MCP to publish a CSV, verify a saved chart, replay the original delivery and rebind to a PostgreSQL view. |
| `make test-integration` | Build and run Shell, Registrar, Ontology and temporary databases. Seed synthetic ERP data and exercise registration, data previews, saved Contracts and fork isolation in Chrome. |
| `make test-products` | Also exercise the separately built Analytics and Explorer workloads, cross-product navigation, publication selection and reads during a Registrar outage. |

Use Chrome or set `CHROME_BIN`. Integration runs require Docker Compose with BuildKit and curl. Each runner creates its own project, uses an ephemeral loopback port by default and removes its containers and volumes on exit. The product suite defaults to `../products/analytics` and `../products/explorer`, or use independent checkout paths.

```sh
make test-products ANALYTICS_DIR=/work/analytics EXPLORER_DIR=/work/explorer
```

The runner reads the platform entries from [the release](deploy/application.yaml) and checks them against [the integration fixture](tests/integration/application.json). The web images use the local Shell SDK. The product API images install their pinned Ontology wheels. Running the tests does not publish images or change installed releases. The default compute tests exercise local execution. [Live Spark replay](modules/ontology/README.md#spark-connect) is opt-in.

## Delivery and ownership

Select [one platform release](deploy/README.md) to install or upgrade Shell, Ontology, Registrar and MCP together. Shipyard reconciles the nine Helm workloads individually. Business applications have their own release schedules and bind to `workspace` and `ontology-api`. Existing installations need an [ownership and data migration plan](deploy/README.md#existing-installations) before switching.

The [vision](docs/architecture/vision.md), [development plans](docs/development/application-development.md) and [research](docs/research/) provide context and include proposed work. Current behavior is described in module guides, public schemas and tests. [AGENTS.md](AGENTS.md) directs engineering agents to the relevant files.
