# Ontology on Shipyard

Open [Ontology](http://127.0.0.1:5391/ontology) or [Pipelines](http://127.0.0.1:5391/ontology/pipelines) under Data in the workspace. The [example declaration](state.yaml) pairs the [0.3.15 API and worker](releases/0.3.15.json) with the [0.3.14 web release](releases/0.3.14.json). This satisfies the minimum API version for Registrar 0.1.2. Check the installed versions before changing a spoke. The hub and its control panel hold deployment metadata. The spoke owns the mapping API, raw data, job queue and results.

| Workload | Release | Responsibility |
| --- | --- | --- |
| ontology-db | postgres 18.7-1 | Dedicated PostgreSQL ledger, queue and connection Secret. |
| ontology-api | ontology-api 0.3.15 | FastAPI on port 8000 and a retained 5 GiB Iceberg claim at `/data`. |
| ontology-worker | ontology-worker 0.3.15 | The same image digest as the API with `python -m src.worker`. Checks queue access and writable storage. |
| ontology-web | ontology-web 0.3.14 | Unprivileged Nginx serves the hosted module, its release manifest, standalone UI and same-origin API proxy. |

The [worker chart](charts/ontology-worker/templates/worker.yaml) schedules the worker on the API's node to share its ReadWriteOnce claim. Both processes read the same PostgreSQL Secret and local catalog. This single-node arrangement is for development. Distributed execution needs a shared catalog and object storage. Back up the ledger and warehouse together. Authentication is still deferred.

For an existing database, follow the [ledger upgrade procedure](../README.md#upgrade-from-a-shared-ledger). The API, worker, web module and consuming products must use the same contract generation.

## Run the installed service

After [installing Registrar](../../registrar/deploy/README.md), run `make -C shell workspace` from the platform root. It forwards to the installed workspace. Run `make -C shell verify-workspace` in a second terminal to verify hosted entries.

For the [local k3d setup](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md), the load balancer binds to host loopback. The sample ingress permits the local Docker and k3s pod subnets. Verify these match your installation. Keep this example private. The [reusable workload fragment](state.yaml) omits ingress. Merge it into a complete declaration when targeting another development spoke. Submitting a fragment by itself would remove omitted workloads.

To populate a fresh local installation with the synthetic datasets, run the following after the worker is ready. The commands preserve existing tables and factory publications.

```sh
export KUBECONFIG="$HOME/.config/k3d/kubeconfig-spoke.yaml"
kubectl --context k3d-spoke -n workloads exec deploy/ontology-api -- python -m examples.erp.seed --home /data --url http://127.0.0.1:8000
curl -fsS http://127.0.0.1:5391/products/ontology/api/ontology/publications/failures_by_site@1
```

The factory seed preserves prior publications and publishes missing outputs in dependency order. Check `GET /ontology/publications` for six outputs including the [lot and gauge link](../docs/links.md), then install the [ordinary Analytics dashboards](../../shell/README.md#analytics-and-ontology).

[The standalone Compose demo](../web/README.md) has separate volumes. You can use [the spoke web workload](http://ontology.localhost:8080/) directly to view the same publication as the shell. The [factory pipeline](http://ontology.localhost:8080/pipelines?pipeline=failures_by_site%401&node=definition) opens with the published results selected.

## Connected factory on local-dev

The initial declaration works with the static seed. The existing local-dev installation also keeps the original `raw.erp_*` tables available for historical runs. Its [connected registry](../examples/registry.spoke.yaml) adds Factory ERP (PostgreSQL) and Quality exports (CSV and Excel). Preserve the following entries in **both** the API and worker values when updating this installation. Merge them with the existing settings for each workload.

```yaml
env:
  ONTOLOGY_REGISTRY: examples/registry.spoke.yaml
secretEnv:
  ERP_READ_URL: {secret: ontology-demo-erp, key: url}
```

The Secret in the workloads namespace holds the read-only URL for the synthetic `ontology_demo_erp` database. Keep the owner credentials out of the connector. Five SQL syncs and the inspection results CSV land in separate `raw.factory_*` tables. The optional Shifts workbook awaits its first upload. Use the backend API for uploads, syncs and binding changes. Open [Pipelines](http://127.0.0.1:5391/ontology/pipelines?pipeline=failures_by_site%401) to inspect each source and its history, or select **Connections** for the full inventory.

### Automatic refresh on the connected factory

The local demo uses the [refresh worker](../docs/refresh-planning.md#enable-automatic-execution). Preserve `ONTOLOGY_REFRESH_ON_CHANGE: "1"` and `ONTOLOGY_REFRESH_INTERVAL: "1"` in the worker’s `values.env` alongside `ONTOLOGY_REGISTRY`. The initial declaration keeps both modes off. Upgrade the API, worker and web together, verify the running digests and review existing policies before enabling scheduling. Then use the API to select the approved published bindings. The six factory selections use on-change mode. Activate Production Lot and Gauge before the link.

To inspect the rollout, open [Inspected With](http://127.0.0.1:5391/ontology/pipelines?pipeline=lot_gauges%401), then **Run history → Refresh decisions**. The quality CSV changes the site report and Gauge independently. The link waits for Gauge and reuses Production Lot. The [read-only workspace check](../../tests/integration/verify-refresh.mjs) also verifies that all five Inspection failures visuals use the same report publication.

## Release workflow

For existing registry artifacts, register the saved release manifests from the sibling `shipyard/` checkout. The hub accepts identical retries.

```sh
bin/hubctl register -hub https://localhost:8443 -ca-cert .certs/ca.crt ../platform-core/ontology/deploy/releases/0.3.14.json
bin/hubctl register -hub https://localhost:8443 -ca-cert .certs/ca.crt ../platform-core/ontology/deploy/releases/0.3.15.json
```

For a new release, choose unused tags. Update the version in [the hosted definition](../web/hosted/release.json), the [integration pin](../../tests/integration/application.json) and the release metadata together. From `ontology/`, log in to the intended registry, set `PRODUCT_REGISTRY` and `PRODUCT_VERSION`, then run the build.

```sh
metadata=$(mktemp)
docker buildx bake --allow=fs.read=../shell --push --metadata-file "$metadata"
jq -r 'to_entries[] | [.key, .value["containerimage.digest"]] | @tsv' "$metadata"
```

Record the returned image digests in the [catalog files](catalog). Keep the API and worker on the same image. The [web build](../web/Dockerfile.hosted) uses the sibling SDK directory as its only Shell build input. Run `npm run build:hosted` from `ontology/web` to produce the same assets and release manifest under `dist/hosted/`. Extract `/srv/web/releases/ontology/<version>.json` from the built web image for the shell pin. Preserve the manifest and assets for each supported version.

From the sibling `shipyard/` checkout, use the [registry credentials for hubctl](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/hubctl.md#publish) and publish the pinned charts and images. The app chart and worker chart have separate roots.

```sh
temp=$(mktemp -d)
bin/hubctl publish -registry localhost:5000 -ca-cert .certs/ca.crt \
  ../platform-core/ontology/deploy/catalog/ontology-api.yaml ../platform-core/ontology/deploy/catalog/ontology-web.yaml > "$temp/apps.json"
bin/hubctl publish -registry localhost:5000 -ca-cert .certs/ca.crt -charts ../platform-core/ontology/deploy/charts \
  ../platform-core/ontology/deploy/catalog/ontology-worker.yaml > "$temp/worker.json"
jq -s 'add' "$temp/apps.json" "$temp/worker.json" > "$temp/releases.json"
bin/hubctl register -hub https://localhost:8443 -ca-cert .certs/ca.crt "$temp/releases.json"
```

Retain the registration manifest. Registration alone leaves the spoke unchanged. Review and submit its complete desired state through `hubctl declare` as described in [local deployment](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md#declared-state). Confirm the applied revision, reported health and worker results before activation.
