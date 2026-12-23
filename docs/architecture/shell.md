# Application shell

**Decision.** Run one optional shell in the customer's spoke. Keep its source in the [Shell module](../../modules/shell/README.md) of the platform repository. Pin its image alongside the built-in web modules in the [platform release](../../deploy/application.yaml). Business applications ship separately. The shell presents the customer's workspace. Shipyard's existing web portal remains the operator's view of deployment and health.

The [product vision](vision.md) explains why independently delivered features and customer forks need to coexist. The [architecture research](../research/application-shell.md) covers Grafana, OpenMRS, browser loading and the Go versus Node measurements.

## Ownership

| Owner | Delivers |
| --- | --- |
| Platform team | One versioned shell image, a small TypeScript SDK, the release format and compatibility checks. |
| Product team | A trusted ES module, its routes and hashed assets, its API and its own release manifest. Each product can run in standalone development. |
| FDE | An application configuration selecting exact releases and specifying the workspace name, landing page, route prefixes, labels, icons and navigation order. A customer fork has its own product ID and version. |
| Shipyard | Publish the shell as a Catalog product, install the selected workloads and gate activation on readiness. Product and platform engineers own bringing upstream fixes into forks. |

Serve the initial document and host assets with Python 3.13, Starlette and Uvicorn. Compile Jinja once and prepare all route documents on activation. Keep discovery, rendering and compression off the request path. The proxy uses one aiohttp connection pool per worker. Use React, TypeScript, Vite, default shadcn components and Lucide for the host UI. Node is a build dependency. The [host comparison](../research/shell-python.md#full-host-comparison) records the latency, startup and memory tradeoffs.

The local [Registrar](registrar.md) uses the same hosted module format as other applications. Adding an entry to shell navigation makes a UI reachable. An FDE registers an instance and edits its Contract separately in Registrar. A backend without a hosted UI can have a Contract too.

## From release to browser

1. **Build.** Each product builds independently. Its manifest names its SDK major, immutable entry, static imports, styles and exact paths relative to its configured base. Map route IDs to their lazy page chunks explicitly. A new product or fork requires no code change in the shell.
2. **Activate locally.** Resolve the selected manifests and application configuration into one revision. Reject missing pins, incompatible SDKs, conflicting paths, unknown navigation targets and unsafe asset paths. Prepare the HTML before serving traffic. Change the active revision as a unit in each process. Keep the last valid local revision if activation fails, including across restarts with persistent state.
3. **Open a deep link.** A request for `/analytics/dashboard?canvas=42` selects the document for `/analytics/dashboard`. The HTML carries the navigation, route index, API bases, entries, revision and import map. Emit the active product's styles and module preloads for the entry, matching page and critical imports. Leave the query string in the browser.
4. **Mount.** The browser needs zero requests to discover the application. JavaScript, styles, fonts and product data still travel over the network. The host reads the embedded configuration and mounts the active module into a dedicated element. No product switch statement or browser call to Shipyard is involved.
5. **Navigate.** Keep one owner of browser history. Push, replace, Back and Forward update location within a mounted product. A product switch unmounts the previous root and cancels outstanding work. A failed import must leave navigation usable. Keep the current revision for the lifetime of a tab.
6. **Upgrade.** Publish new assets first. Retain old hashed files and compatible APIs for the supported session window. An old tab can visit a lazy page for the first time after activation. A cache hit alone cannot guarantee this. Adjacent revisions may be visible during a multi-replica rollout.

## Runtime interface

A product exports `mount(element, context)` and returns a cleanup function. The context provides its base path, API prefix, current URL, navigation with push or replace, and location subscriptions. The host adapts this interface to single-spa. Each product owns its React root, providers, data fetching, assistant, local state and scoped styling. Direct native ES module imports select the release. A browser import map can share a compatible React and renderer pair including the JSX runtime. A fork may bundle its own pair.

A product can contribute multiple sidebar links and additional unlisted routes. The host understands layout modes and route metadata. It has no business knowledge of canvases, sites or inspections. Use exact pathnames and query parameters in the first iteration. Scope product styles and portals to the product's mount. Only approved first-party code can share this JavaScript environment.

## Traffic in a spoke

| Path | Owner |
| --- | --- |
| `/` and registered page paths | Shell HTML with local application state |
| `/shell/assets/…` | Compiled host assets packaged in the Shell image |
| `/products/analytics/assets/…` | Analytics web image with versioned files and a real 404 for missing chunks |
| `/products/analytics/api/…` | Same Analytics web image forwarding to its private API, preserving streaming responses |

Use one origin behind the [spoke gateway](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/requirements.md#networking). One prefix per product fits the current ingress model. The shell has no database or dependency on a live hub. A new tab must work during hub disconnection given a local revision and reachable product workloads.

## Delivery sequence

**First local build.** Serve a file-based application with independently compiled example products in `modules/shell/`. Exercise direct links, query replacement, styling, cleanup, errors and revision changes against the running host in a browser. Allow local product files to stand in for gateway routes. Keep examples outside the shell image.

**First real integration.** [Analytics and AI Search](#application-installation) now run behind a shared local gateway with their own PostgreSQL databases. Standalone development remains available for each product.

**Deployment work.** Add release publication, configuration projection, durable storage and readiness checks for assets and APIs before promotion. Verify gateway routing, coordinated upgrades and asset retention. [Current release channels](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/release-channels.md) promote individual workloads. A local revision switch alone cannot coordinate that rollout.

**Deferred.** Authentication and authorization, personalized navigation, ontology bindings, cross-product search and notifications. Before customer access, filter the document by session and authorize each API independently. Keep credentials out of HTML. Hiding a link grants no protection.

## Acceptance criteria

- With the host script delayed, the first HTML already starts the active entry and matched lazy chunk. No unrelated product or page downloads. No bootstrap, registry, manifest or session discovery request.
- A query change preserves the current React root. Leaving a product cleans it up. A slow or broken product cannot replace another product's view.
- A configuration change can add or remove a product without rebuilding the host. An invalid change leaves the last valid revision serviceable. A new process can recover locally without the hub.
- Measure the server separately from time to usable content. Initial targets are under 10 ms p95 for a warm document response locally and under 100 KiB compressed host JavaScript. Measure field LCP and INP at p75 before treating 2.5 seconds and 200 ms as achieved.

## First local build

The following records the original Go baseline. For the current host see [Python for the Shell host](../research/shell-python.md).

The `modules/shell/` directory includes a runnable host, SDK, two independent example builds and a Dockerfile. See the [Shell guide](../../modules/shell/README.md) for the product interface and runtime variables. Run `make run` there and open [the example workspace](http://127.0.0.1:5390/). The asset register uses synthetic inventory. Inspections saves records in the browser and exercises the URL replacement required by the Analytics editor.

On 19 December 2026, `make test` passed the Go race tests, static checks and headless Chrome checks. The Docker image also served both examples with product assets mounted read-only.

- With the host script held back, Chrome requested the selected product entry and inspection editor chunk. There were zero discovery requests and no requests for the asset register or inspection history page. Host JavaScript totaled 96,707 bytes over gzip, including React and its renderer.
- Canceling either a link change or Back preserved a draft. After saving, one Back returned to the log. A stale import could finish without replacing the new product. A failed import left navigation available.
- The same binary accepted a product removal and later reactivation. A tab on the previous revision opened a previously unused page after removal. An invalid change left the valid configuration available across a process restart.
- Warm HTML requests for `/inspections/record?id=42` over local HTTP had a median p95 of 0.448 ms across three runs with 16 concurrent clients. Each run used 250 warmup requests per client and 8,000 timed requests in total. The client read the complete gzip response. This measures the two-product demo over loopback. TLS, gateway latency, browser rendering and business data are outside that measurement.

## Application installation

The [local workspace](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/local.md#workspace) uses the same Shipyard application lifecycle as an on-premises spoke. k3d supplies Kubernetes. The operator chooses the gateway and service addresses. The platform release supplies the base navigation in `SHELL_BASE_WORKSPACE`. Shipyard owns `SHELL_WORKSPACE` for separately installed applications. Each hosted application supplies its own web manifest. Installing an application with a Shell binding updates the workspace declaration. The agent waits for the hosted services before rolling out Shell. Removing an application withdraws only its own entries.

Register an instance and map its inputs separately in [Registrar](registrar.md). Shipyard passes the operator-supplied application ID to the product backend through an ordinary setting. Changes to that instance's Contract take effect independently of installation. The [two existing products](https://github.com/jakegill-harmonyai/product-catalog/blob/main/README.md#install-the-data-applications) exercise this workflow.

The [hosted Shell checks](../../modules/shell/apps/web/verify-workspace.mjs) follow the actual navigation and entry assets. The [product checks](../../tests/integration/verify-catalogs.mjs) compare each application's visible publications with the corresponding application-scoped Ontology response. Both checks are read-only. Tests that withdraw access or create synthetic registrations run in a disposable fixture.
