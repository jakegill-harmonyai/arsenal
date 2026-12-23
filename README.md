# Platform

Shell hosts applications. Ontology supplies shared data. Registrar registers applications and binds their inputs. The three modules share source and integration tests, and each publishes its own artifacts. Shipyard delivers those artifacts to a spoke.

**Building a customer application?** Start with the [Acme Inspections repository layout](docs/development/customer-applications.md) and [working input examples](examples/inputs/README.md). The [architecture decision](docs/decisions/0001-platform-repository.md) explains the repository split and its precedents.

| Directory | Responsibility | Start here |
| --- | --- | --- |
| [shell/](shell/README.md) | Starlette host, navigation, routing, web module lifecycle and proxy | [Hosting SDK](shell/sdk/index.ts) |
| [ontology/](ontology/README.md) | FastAPI, Iceberg pipelines, data definitions, Contracts and application reads | [HTTP schema](ontology/openapi.json) · [Python client](ontology/sdk/README.md) |
| [registrar/](registrar/README.md) | Application registrations, previews and Contract editor | [HTTP schema](registrar/openapi.json) · [Ontology adapter](registrar/src/services/ontology.py) |
| [examples/](examples/inputs/README.md) | Named inputs and factory dashboards for optional business products | [Inspection requirements](examples/inputs/inspection-tools.json) |
| [tests/](tests/) | Public interface compatibility and disposable multi-module tests | [Integration runner](tests/integration/run.sh) |

## Run locally

From this directory, run `make -C shell run` with uv, Python 3.13, Node 24 and npm. Open [the example workspace](http://127.0.0.1:5390/). Its example modules store synthetic records in the browser. It needs no product checkout or running cluster.

For a connected environment see [Ontology](ontology/README.md#run-the-service-locally) and [Registrar](registrar/README.md#develop-separately). Their commands run inside the indicated module. Each has its own Python 3.13 environment managed by uv, PostgreSQL database and web dependency lockfile.

To inspect an existing installation, follow [the workspace guide](shell/README.md#open-an-installed-workspace). `make -C shell workspace` forwards to the selected Kubernetes service. It does not deploy or seed data.

## Verification

Run these commands from the repository root. The standalone checks require no external product sources.

| Command | Coverage |
| --- | --- |
| `make test-compatibility` | Python standard library checks for public schemas, hosted routes, release pins and local documentation links. |
| `make test` | Compatibility checks, Shell proxy and Chrome checks, Python tests, web tests, lint, standalone and hosted builds. For database coverage use `TEST_DATABASE_URL` pointing at disposable PostgreSQL. |
| `make test-integration` | Build and run Shell, Registrar, Ontology and temporary databases. Seed synthetic ERP data and exercise registration, data previews, saved Contracts and fork isolation in Chrome. |
| `make test-products` | Also exercise the separately built Analytics and Explorer workloads, cross-product navigation, publication selection, named inputs and reads during a Registrar outage. |

Use Chrome or set `CHROME_BIN`. Integration runs require Docker Compose with BuildKit and curl. Each runner creates its own project, uses an ephemeral loopback port by default and removes its containers and volumes on exit. The product suite defaults to `../products/analytics` and `../products/explorer`, or use independent checkout paths.

```sh
make test-products ANALYTICS_DIR=/work/analytics EXPLORER_DIR=/work/explorer
```

The fixtures pin the web versions in [application.json](tests/integration/application.json). The test images use the local platform SDKs. Running the tests does not publish images or change installed releases. The default compute tests exercise local execution. [Live Spark replay](ontology/README.md#spark-connect) is opt-in.

## Delivery and ownership

Keep [Shell](shell/deploy/application.yaml), [Registrar](registrar/deploy/README.md) and [Ontology](ontology/deploy/README.md) releases independent. The [Shipyard checkout](https://github.com/jakegill-harmonyai/shipyard) is needed for the documented operator commands only. The deployment examples assume it is next to a checkout called `platform-core`. Substitute your checkout path if it differs.

The [vision](docs/architecture/vision.md), [development plans](docs/development/application-development.md) and [research](docs/research/) provide context and include proposed work. Current behavior is described in module guides, public schemas and tests. [AGENTS.md](AGENTS.md) directs engineering agents to the relevant files.
