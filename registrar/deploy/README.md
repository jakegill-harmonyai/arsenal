# Registrar on Shipyard

[Registrar](application.yaml) owns `registrar-api`, `registrar-web` and a retained 2 GiB PostgreSQL store called `registrar-db`. Bind an existing Ontology API with Contract support (0.3.15 or later in the 0.3 series). Keep the installation private while authentication is deferred.

## Existing Developer Console installations

Shipyard treats `registrar` as a new application. The [original releases](legacy/releases/0.1.2.json) keep their `developer` identity and image digests. Installing Registrar creates an independent database. It leaves the old store and existing clients in place.

Before switching an existing installation, back up the registration database and plan a cutover with a single writer. Restore the records with their original UUIDs and revisions into the new store. Ontology uses those UUIDs to resolve saved Contracts. Verify an existing application's selections and reads before retiring the previous installation. Update bookmarks from `/developer` to `/registrar`, direct API clients from `/developer/applications` to `/registrar/applications` and hosted clients to `/products/registrar/api/registrar/applications`. There is no automatic migration or route alias.

## Publish Registrar

Version `0.1.3` is the first Registrar candidate. The [local hosted manifest](releases/hosted/0.1.3.json) records the web build. The install examples require published images and packaged bundles.

Follow the [Shipyard publication workflow](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md). Publish the app chart 0.3.0 first. For each release, select unused image tags and update the [application](application.yaml), [web release](../web/hosted/release.json) and installation selections together. With Shipyard alongside `platform-core/`, build `bin/hubctl` in Shipyard and configure Docker and hubctl registry credentials. Run from `registrar/`.

```sh
set -eu
export PRODUCT_REGISTRY=localhost:5000
export PRODUCT_VERSION=$(jq -r .version web/hosted/release.json)
build=$(mktemp -d)
docker buildx bake --allow=fs.read=../shell --push --metadata-file "$build/images.json"
../../shipyard/bin/hubctl package -registry "$PRODUCT_REGISTRY" -ca-cert ../../shipyard/.certs/ca.crt \
  deploy/application.yaml > "$build/bundle.json"
jq -e --slurpfile images "$build/images.json" \
  'all(.releases[]; .images[0].digest == $images[0][.product]["containerimage.digest"])' "$build/bundle.json"
jq -f deploy/local-dev.jq "$build/bundle.json" > "$build/local.json"
docker run --rm --network none --entrypoint cat "$PRODUCT_REGISTRY/products/registrar-web-hosted:$PRODUCT_VERSION" \
  "/srv/web/releases/registrar/$PRODUCT_VERSION.json" > "$build/hosted.json"
cmp "deploy/releases/hosted/$PRODUCT_VERSION.json" "$build/hosted.json"
cp "$build/bundle.json" "deploy/releases/$PRODUCT_VERSION.json"
cp "$build/local.json" "deploy/releases/$PRODUCT_VERSION-local.1.json"
```

## Install on local-dev

The [local spoke](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md) needs base workloads, PostgreSQL 18.7-1, the pinned charts and images, and [Workspace](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md#workspace). Both the [portable selection](installation.example.yaml) and [local selection](local-dev.yaml) bind Workspace. The local variant also exposes `registrar.localhost` on the k3d loopback gateway. Check the [allow list](local-dev.jq) if the k3d or pod subnet changes.

After publication, run from `shipyard/`. Review the preview for the expected spoke, three new workloads and preservation of existing workloads.

```sh
registrar=../platform-core/registrar/deploy
bin/hubctl register-application -hub https://localhost:8443 -ca-cert .certs/ca.crt "$registrar/releases/0.1.3.json"
bin/hubctl register-application -hub https://localhost:8443 -ca-cert .certs/ca.crt "$registrar/releases/0.1.3-local.1.json"
bin/hubctl install -hub https://localhost:8443 -ca-cert .certs/ca.crt -preview "$registrar/local-dev.yaml"
```

Apply the reviewed selection and inspect the result.

```sh
bin/hubctl install -hub https://localhost:8443 -ca-cert .certs/ca.crt "$registrar/local-dev.yaml"
curl -fsS --cacert .certs/ca.crt https://localhost:8443/v1/spokes/local-dev/status | jq .summary
```

Wait for matching applied and desired revisions, completed deployment and ready health. Open [Registrar](http://workspace.localhost:8080/registrar) through the gateway or [forward the service](../../shell/README.md#open-an-installed-workspace). [Install the products](https://github.com/jakegill-harmonyai/product-catalog/blob/main/README.md#install-the-data-applications) with their own registration UUIDs. Use `hubctl install` for upgrades.
