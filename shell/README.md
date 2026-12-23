# Application shell

A customer workspace served by Starlette on Uvicorn. The React host renders navigation from the workspace revision in the first HTML response. Each trusted product builds its own ES modules and registers its public routes. A new browser tab needs only the initial document to discover the workspace.

## How a request reaches an application

[Startup](src/main.py) loads the selected [release manifests](src/activation.py). [Route resolution](src/workspace.py) validates each pin, route and navigation target. [Jinja](web/static/document.html) renders the workspace data, import map, styles and preloads into one [prepared document](src/documents.py) per route. Each request selects the matching identity or gzip bytes. React mounts the active application in the browser. See the [host measurements](../docs/research/shell-python.md#full-host-comparison).

The [HTTP proxy](src/proxy.py) forwards only registered `/products/<id>/assets/` and `/products/<id>/api/` paths. It streams both directions, passes through the original query and content encoding, and cancels upstream work on disconnect. The connection pool stores no user cookies. Product servers retain responsibility for downstream authentication, application errors and redirects.

Run one worker per container. A Shipyard rollout supplies a complete workspace at startup. File mode supports `SIGHUP` in a single process. Multiple independent processes would each need a reload.

## Install with Shipyard

The Python image uses the existing [Dockerfile path](cmd/shell/Dockerfile) and port 8080. The [application](deploy/application.yaml) and [installation example](deploy/installation.example.yaml) target candidate `0.1.1`. Publish and register that version before selecting it. The [previous bundle](deploy/releases/0.1.0.json) and [local-dev selection](deploy/local-dev.yaml) still reference the Go release. Preserve the existing image tags and digests.

[Shipyard](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/applications.md) updates `SHELL_WORKSPACE` when products bind to the host. The release can also provide `SHELL_BASE_WORKSPACE`. Shell validates both lists together before loading web manifests. Duplicate IDs or base paths prevent activation. Installed products come first, so their first navigation route remains the landing page. With only base entries, the first base route is home. Two empty lists yield an empty, ready host. Unset both for local file configuration.

## Open an installed workspace

The shared workspace runs on a Kubernetes spoke. A local spoke uses k3d. [Install Workspace and the hosted applications](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md#workspace) through the same Shipyard workflow used on other spokes. The agent applies the declaration. Shell discovers each selected web release at startup and serves its navigation, assets and API from the same origin.

Open [the local gateway](http://workspace.localhost:8080/) after rollout. To access the same service on loopback port 5391, run the following from this repository and leave it running.

```sh
make workspace
```

This forwards to `service/workspace` in `workloads`. The default kubeconfig is `~/.config/k3d/kubeconfig-spoke.yaml` and the context is `k3d-spoke`. Override `SPOKE_KUBECONFIG`, `SPOKE_CONTEXT`, `WORKSPACE_SERVICE` or `WORKSPACE_PORT` as needed. Ctrl-C closes the tunnel. Restart it after a Shell pod replacement. `make workspace-spoke` is an alias.

Run `make verify-workspace` in a second terminal. The check reads navigation from the served document, follows each route and requests each module entry. Set `WORKSPACE_URL` to check an existing gateway instead. An empty Shell responds to `/readyz` before the first application is installed.

### Registrar

Use [Registrar](http://127.0.0.1:5391/registrar) to register each instance, select resources and map inputs. The registration UUID stays with the instance through upgrades. The operator supplies this UUID to the product through its installation settings. Changing a Contract takes effect on the next scoped read.

### Ontology

[Ontology](http://127.0.0.1:5391/ontology) and [Pipelines](http://127.0.0.1:5391/ontology/pipelines) use the spoke's existing API and data. The shared workspace never seeds, copies or resets that data. Use the [factory example](../ontology/deploy/README.md#run-the-installed-service) to populate an empty demonstration spoke.

### Analytics and Ontology

Follow the [application installation steps](https://github.com/jakegill-harmonyai/product-catalog/blob/main/README.md#install-the-data-applications) for Analytics and Explorer. Each application has its own registration, Contract and PostgreSQL store. With the tunnel open, `node ../tests/integration/verify-catalogs.mjs` compares the actual product catalogs with the publications visible to those registrations. It expects at least one dataset per product. The check only reads data.

Try the [input mapping examples](../examples/inputs/README.md) for a portable inspection dashboard and object link traversal.

After the workspace is ready, run `make example-dashboards` from this directory for the factory examples. It validates the visuals and creates and publishes missing dashboards through the standard Analytics API. It skips matching titles, including drafts. [Inspection failures](../examples/dashboards/inspections.json) shows counts by site. [Production plan](../examples/dashboards/production.json) shows planned units by part. Open [Dashboards](http://127.0.0.1:5391/analytics/dashboards) and use the pencil to edit either example.

To verify independent authoring, create a report and choose **Charts → Bar → Production plan (v1)**. Drag **Part** to the X-axis and **Planned units** to the Y-axis. The editor infers Sum from the published measure. The four parts total 26,280 units across 240 orders in the original factory seed.

## Isolated tests and example modules

At the repository root, `make test-integration` exercises Shell, Ontology and Registrar using their hosted images. `make test-products` also tests Analytics and Explorer. The [test runner](../tests/integration/run.sh) uses isolated databases and a separate Compose project. See [the platform test guide](../README.md#verification).

### Run the standalone example workspace

Use uv, Python 3.13, Node 22.18 or later, npm and Make. From `shell/` run the following command.

```sh
make run
```

Open [the workspace](http://127.0.0.1:5390/). Select **Inspections**, start an inspection, enter an asset ID and an observation, then save it. The URL gains a record ID under `/inspections/record/`. Previous bookmarks with `?id=` still work. Back returns to the log, and a bookmark reopens the record. These two example products use synthetic inventory and browser-local inspection records. Neither needs an API, a database, a running hub or customer data. Use `make run SHELL_ADDR=127.0.0.1:5393` to change ports.

| Command | Result |
| --- | --- |
| `make build` | Build the React host and sync the locked Python environment into `.venv/`. |
| `make demo` | Also build the example products separately and initialize `.local/application.json` if absent. |
| `make test` | Build the demo, run Ruff and pytest, check the proxy over loopback and exercise the host in headless Chrome. Set `CHROME_BIN` for a custom executable. The test deliberately blocks one module and rejects a bad revision. |
| `make image` | Build `platform-shell:local` from the host alone. The non-root image listens on port 8080. |

## Change the application

Edit `.local/application.json`, initialized from [the example configuration](examples/application.json). Give the change a fresh `revision`. Reorder the products, change the sidebar labels or remove Inspections. Keep `home` pointed at a registered path. Send `kill -HUP <pid>` to the shell PID in the startup log. Reload the browser to see the revision. The process also reads the configuration on startup.

The resolver joins each product pin with `releases/<id>/<version>.json` beside the application file. A product gets one unique base path such as `/inspections`. Its release defines route IDs, page titles, relative paths, layouts, the SDK major and content-hashed filenames. The empty relative path owns the base URL. Navigation references route IDs in display order. Unlisted pages still support direct links. Available layouts are `standard` with sidebar, `fullscreen` with a compact header, and `viewer` without either. The icon names in [main.tsx](web/src/main.tsx) are Lucide names. Unknown icons use a grid.

A route defaults to an exact match. Set `subpaths` to `true` when the product owns nested URLs. For example, the [Inspections release](web/build-examples.ts) registers `/record` once. The product handles `/inspections/record/<id>` itself. Both browser navigation and direct requests prefer exact matches, then the nearest declared parent. The first response contains that route's layout, styles and module preloads. The product handles missing records and unknown paths within its registered subtree. Upgrade Shell before installing a manifest that uses this optional field.

Every change validates as one unit. Local file mode also checks declared assets before activation. The server prepares HTML, saves a copy of the resolved inputs when configured, then replaces the active revision. A bad reload leaves the previous revision active. On startup an unusable configuration falls back to the saved inputs if their assets are still available. Existing documents keep their own revision. Retain older assets and compatible APIs until those sessions expire.

| Variable | Purpose |
| --- | --- |
| `SHELL_WORKSPACE` | JSON array managed by Shipyard. Either workspace variable selects hosted mode. |
| `SHELL_BASE_WORKSPACE` | Optional JSON array of hosted entries owned by the host release, in the same format. |
| `SHELL_CONFIG` | Application file. The container defaults to `/config/application.json`. |
| `SHELL_ADDR` | HTTP listener. The local process defaults to `127.0.0.1:5390`. |
| `SHELL_STATE` | Optional last valid bundle file in an existing writable directory. Use a persistent volume for restart recovery. |
| `SHELL_PRODUCTS` | Optional local directory containing `<id>/assets/`. Leave unset behind the spoke gateway. |

For a smoke test with Docker, run `make demo image`, then start the image with read-only example inputs.

```sh
docker run --rm -p 127.0.0.1:5390:8080 \
  -v "$PWD/.local:/config:ro" -e SHELL_PRODUCTS=/config/products platform-shell:local
```

The server exposes `/healthz` and `/readyz`. They cover the shell process with an active revision. Deployment must check product readiness separately.

## Add a product

1. Implement [SDK 1](sdk/index.ts). Export an asynchronous `mount(element, context)` that returns a disposer. Render into the supplied element. Remove any portals and dynamically added styles on disposal. Pass `context.signal` to requests. Clean up your React root, listeners and subscriptions on exit.
2. Use `context.location`, `onLocationChange` and `navigate` for routing. An in-product URL change preserves the mount. Call `setDirty(true)` after an edit and clear it on save before replacing the query string. The [inspection entry](web/examples/inspections/index.tsx) shows the adapter.
3. Build independently with a public asset base of `/products/<id>/`. Externalize `react`, `react-dom`, `react-dom/client`, `react/jsx-runtime` and `react/compiler-runtime` for the shared React 19 pair, or bundle a private matched pair. Use [releaseManifest](sdk/manifest.ts) with Vite’s build manifest and explicit lazy page keys. [The example builds](web/build-examples.ts) show the input and outputs. No product source belongs in the compiled host.
4. Supply the release file and publish the referenced assets. Add the pin, navigation and base path to the application. On a spoke Shell discovers the manifest and proxies assets and API requests to the selected web workload. Product requests use `context.apiBase` at `/products/<id>/api`. The local file handler serves assets only.
5. Test direct links with a cold browser, failed imports, cleanup and older open tabs during upgrades. See [the executable browser checks](web/verify.mjs).

### Hosted builds and styles

The [Vite adapter](sdk/build-vite.mjs) is optional. Run it from a product web package after checking its `hosted/` entry. It reads `hosted/release.json`, uses that package's Vite configuration, and writes `dist/hosted/assets/` and `dist/hosted/releases/<id>/<version>.json`. Only the SDK directory is needed for this adapter. Standalone builds keep their own configuration. Other build tools can emit the same files.

The workspace controls use a declarative shadow root. A slot displays the single active product in the ordinary document, where its theme, body portals, chart color lookups and print styles share the same CSS. Shell requests the release styles and entry module in parallel and waits for both before mounting. Navigating to another product removes the previous stylesheet. A failed download leaves workspace navigation available for recovery. The Vite adapter collects lazy CSS into one stylesheet per product so late imports cannot leave document styles behind. JavaScript pages remain lazy. Keep document-level rules compatible with the shared viewport and leave the host element alone.

Only trusted code may run here. All modules share the page's privileges. Authentication and product API authorization remain deferred.
