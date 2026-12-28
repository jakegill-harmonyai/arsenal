# Deploy the platform

[platform-core](application.yaml) is one Shipyard application. Select its version once with [an installation](installation.example.yaml). Shipyard creates one desired revision and reconciles nine Helm workloads in dependency order. A rollout can briefly serve mixed versions. Keep adjacent versions compatible.

| Workload | Depends on | Role |
| --- | --- | --- |
| `ontology-db` | — | Retained PostgreSQL data for Ontology |
| `ontology-api` | `ontology-db` | API and retained Iceberg warehouse |
| `ontology-worker` | `ontology-api`, `ontology-db` | Same API image with the [worker chart](charts/ontology-worker/Chart.yaml) |
| `ontology-web` | `ontology-api`, `ontology-worker` | Ontology and Pipelines |
| `registrar-db` | — | Separate retained PostgreSQL data for Registrar |
| `registrar-api` | `registrar-db`, `ontology-api` | Registrations and Contract editor API |
| `registrar-web` | `registrar-api` | Registrar frontend |
| `mcp-api` | `ontology-api`, `registrar-api` | [Hosted MCP tools](../modules/mcp/README.md) over the management SDK |
| `workspace` | `ontology-web`, `registrar-web`, `mcp-api` | Shell and the public entry point |

The platform supplies the two built-in web registrations in `SHELL_BASE_WORKSPACE`. Leave `SHELL_WORKSPACE` set to `"[]"` in the application. Shipyard fills it when independent products bind to `workspace`. Reserve the IDs `ontology` and `registrar` and paths `/ontology` and `/registrar`. Shell checks collisions across both lists at startup. Bind data consumers to `ontology-api` as before.

## Build and verify

Run from the repository root. [Docker Bake](../docker-bake.hcl) builds six distinct images. The worker reuses the API image. Shipyard supplies PostgreSQL. The module Compose files remain available for development.

```sh
docker buildx bake --print
helm lint deploy/charts/ontology-worker --set image=local.test/ontology-api:dev
make test-compatibility
make test-integration
```

The integration test reads the platform navigation directly from the release. Run `make test-products` with the products checkouts to exercise a second workspace revision with business applications installed.

## Package a release

The target registry must have the [pinned Ontology web image](releases/ontology/0.3.17.json), `charts/app:0.3.0` and `charts/ontology-worker:0.1.1`. The hub must have the PostgreSQL Catalog release `18.7-1`. Follow the [Shipyard publication workflow](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md) for chart publication and registry credentials.

Build only the new components using unused tags. The example assumes a sibling Shipyard checkout and its local registry and CA. It pushes images and writes the bundle to a temporary directory.

```sh
set -eu
export PRODUCT_REGISTRY=localhost:5000
hubctl=../shipyard/bin/hubctl
ca=../shipyard/.certs/ca.crt
build=$(mktemp -d)
PRODUCT_VERSION=0.1.3 docker buildx bake workspace ontology-api registrar-api registrar-web mcp-api \
  --set "ontology-api.tags=$PRODUCT_REGISTRY/products/ontology-api:0.3.21" \
  --set "registrar-api.tags=$PRODUCT_REGISTRY/products/registrar-api:0.1.6" \
  --set "mcp-api.tags=$PRODUCT_REGISTRY/products/mcp-api:0.1.3" \
  --set "workspace.tags=$PRODUCT_REGISTRY/products/shell:0.1.11" \
  --metadata-file "$build/images.json" --push
"$hubctl" package -registry "$PRODUCT_REGISTRY" -ca-cert "$ca" \
  deploy/application.yaml > "$build/bundle.json"
jq -e --slurpfile images "$build/images.json" '
  [.releases[] | select(.product != "ontology-web")] |
  length == 6 and all(.[];
    .images[0].digest == $images[0][if .product == "shell" then "workspace" elif .product == "ontology-worker" then "ontology-api" else .product end]["containerimage.digest"])
' "$build/bundle.json"
```

Keep the verified bundle as a release artifact. For future upgrades bump the platform version and the affected component pins. Keep the API and worker on the same digest. For a web change, update the hosted release, base registration and [test fixture](../tests/integration/application.json) together. Save the built manifest in `deploy/releases/<module>/hosted/`. Keep published versions immutable.

## Preview a new installation

Use a fresh spoke with the required storage class. Keep access private while authentication is deferred. Set `HUB` to the target hub URL and adjust the example spoke ID in the copied selection. Registration writes the release to the hub. The preview leaves the spoke unchanged.

```sh
cp deploy/installation.example.yaml "$build/installation.yaml"
"$hubctl" register-application -hub "$HUB" -ca-cert "$ca" "$build/bundle.json"
"$hubctl" install -hub "$HUB" -ca-cert "$ca" -preview "$build/installation.yaml"
```

Review the nine owned workloads and preservation of unrelated installations. Apply the reviewed selection with the same install command after removing `-preview`. Wait for matching revisions and healthy workloads. [Forward the workspace](../modules/shell/README.md#open-an-installed-workspace), then open [Ontology](http://127.0.0.1:5391/ontology) and [Registrar](http://127.0.0.1:5391/registrar). The [factory data and worker guide](ontology.md) covers optional seeding and storage.

For a new local k3d installation, `jq -f deploy/local-dev.jq "$build/bundle.json"` produces a separate `-local.1` bundle. Verify the subnet allow list, register that bundle and select its matching version to expose only `workspace.localhost` through the loopback gateway.

## Workspace MCP

The Shell forwards only `/mcp` to `SHELL_MCP_URL`. Keep the MCP workload private. The base manifest selects inspection-only production. Set `MCP_TARGET` to `staging` in a staging release. The local overlay selects `dev-local`. To permit reviewed changes on a trusted development network, set `INDUSTRIALIZE_MCP_WRITES` to `"1"` on `mcp-api` before registration. When upgrading, retain the installed web registrations, persistent storage and source settings. Remove the old API write flags. Update editor connections to use the [workspace endpoint](../modules/mcp/README.md).

## Existing installations

Shipyard tracks workload ownership by application. It cannot adopt overlapping workloads from the earlier individual installations or a manual declaration. Keep the current local-dev selection until a migration is planned. The [previous inputs](legacy/) and [release history](releases/) are for reference. Applying a partial declaration can remove unrelated workloads.

For a cutover, inventory application bindings, database credentials, storage claims, connector settings and refresh policies. Back up both databases and the Iceberg warehouse consistently. Restore and validate on an isolated spoke before switching consumers. Verify the original registration IDs, saved Contracts and business product reads.

The [original Developer Console releases](releases/developer/0.1.2.json) keep their `developer` identity and image digests. Registrar uses a different database.

Before switching an existing installation, back up the registration database and plan a cutover with a single writer. Restore the records with their original UUIDs and revisions into the new store. Ontology uses those UUIDs to resolve saved Contracts. Verify an existing application's selections and reads before retiring the previous installation. Update bookmarks from `/developer` to `/registrar`, direct API clients from `/developer/applications` to `/registrar/applications` and hosted clients to `/products/registrar/api/registrar/applications`. There is no automatic migration or route alias.
