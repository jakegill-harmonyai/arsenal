# Application shell architecture

**Recommendation, 19 December 2026.** Ship the shell as an independently versioned, optional [Catalog product](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/catalog.md) in each customer spoke. Use a Go HTTP server and a TypeScript browser host. Build the host UI with React and Vite. Mount one independently released business application at a time. Keep the product interface independent of React.

This is a design recommendation. The [vision](../architecture/vision.md#how-the-shell-composes-the-application) describes the customer experience. The following choices describe how to deliver it.

## Ownership and deployment

| Owner | Responsibility |
|---|---|
| Shipyard | Deliver pinned releases, check dependencies, apply policy and observe health. The hub can operate a spoke that has no shell. |
| Shell maintainers | Own one image, its release cadence, the manifest schema, a small browser SDK and compatibility tests. The image contains the Go server and its compiled navigation UI. |
| Product team | Publish client assets, an entry module, supported routes, layouts, API location and required SDK version alongside each product release. Keep product data and business logic here. |
| FDE | Select releases, including customer forks, and configure branding, labels, order, landing page and navigation groups. |

The platform keeps the host in [modules/shell/](../../modules/shell/README.md). A first-party product can be installed by Shipyard while remaining useful in a standalone development environment. Start with one shell workload. A separate shell database, remote registry service and second administrative portal would add operations to a path that can be served from a file.

The [spoke networking model](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/requirements.md#networking) puts customer traffic behind the local gateway. A user must be able to open a new dashboard tab while the hub is disconnected. This follows [AWS guidance on static stability](https://docs.aws.amazon.com/whitepapers/latest/aws-fault-isolation-boundaries/static-stability.html). The shell needs a durable, last-known-good local configuration so a process restart also succeeds without contacting the hub.

## Production precedents

| Reference | Documented behavior | What to adopt |
|---|---|---|
| Grafana | The server discovers and registers plugins, then sends their entry URLs in the [initial HTML](https://grafana.com/developers/plugin-tools/key-concepts/plugin-lifecycle). An app can [declare navigation entries](https://grafana.com/developers/plugin-tools/tutorials/build-an-app-plugin) and load on demand. | Resolve navigation and active releases before sending HTML. Opening one dashboard should require zero browser requests for product discovery. |
| OpenMRS O3 | Each [independently published frontend](https://o3-docs.openmrs.org/en-US/docs/frontend-modules/overview/) describes its routes and exports lifecycle functions. A registry records contributions, and an import map locates bundles. Its [shell](https://o3-docs.openmrs.org/en-US/docs/app-shell/) combines single-spa routing with a Module Federation loader. | Separate what a product contributes from where its code lives. OpenMRS generates the registry during [distribution assembly](https://o3-docs.openmrs.org/en-US/docs/recipes/create-a-distribution/). For Shipyard, resolve it when activating a release so the shell image can stay fixed. |

## One document resolves composition

1. **At build time**, product CI emits an ES module and a route-to-assets manifest. Use [Vite's build manifest](https://vite.dev/guide/backend-integration) to capture the entry, styles and static imports. The product must also map each route ID to its lazy page chunk. The bundler cannot infer which business URL selects which dynamic import.
2. **At activation**, combine pinned product manifests and the FDE's application configuration. Reject duplicate routes, invalid module locations and incompatible SDK versions. Verify the advertised assets and API are ready. Publish a complete revision locally, then switch the in-memory snapshot. Keep the previous valid revision on failure. This switch is atomic within one process. Replicas must tolerate reading adjacent revisions during rollout.
3. **On a direct visit** to `/analytics/dashboard?canvas=42`, match the route in memory and serve the shell HTML. Embed a safely serialized, compact route index, navigation, layout, API bases, revision and versioned entry URLs. If using an import map, emit it before the module tags and preloads. Keep build metadata, unrelated asset graphs and credentials off the wire.
4. **In the first HTML**, link the shell styles and the active page's styles. Use [modulepreload](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/modulepreload) for the product entry, matching lazy page and critical shared imports. Leave unrelated pages and other products unloaded. Load the corresponding styles when navigating to a new product.
5. **In the browser**, read the embedded data, build the sidebar and mount the product for the active URL. The product requests its business data. The shell can discover all routes without an extra request. Code, styles and business data still cross the network.
6. **On upgrade**, new documents receive the active revision. Existing tabs can keep their current revision until a safe refresh. Serve old lazy chunks for the supported session window and keep the API compatible during that interval. [Immutable cache headers](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control) help with previously fetched assets. A chunk an old tab has never opened must still exist on the server.

A local JSON file is enough for the first proof. For deployment, a shell-specific chart could project a ConfigMap into a directory. [Kubernetes projects updates eventually](https://kubernetes.io/docs/concepts/configuration/configmap/). A reload must validate the entire file before swapping. The [current generic app chart](https://github.com/jakegill-harmonyai/shipyard/blob/main/charts/app/templates/deployment.yaml) exposes environment variables and persistent storage. Manifest projection and coordinated activation remain design work. Today's [release channels](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/release-channels.md) promote one single-image workload at a time.

## The browser contract

Decide how the shell mounts a product independently of how it downloads JavaScript. [single-spa](https://single-spa.js.org/docs/faq/) selects applications by route. Its [lifecycle](https://single-spa.js.org/docs/building-applications/) defines initialization, mounting and cleanup. Its [loading guidance](https://single-spa.js.org/docs/recommended-setup/) covers native ES modules, import maps and Module Federation. OpenMRS demonstrates that these decisions can evolve separately.

Two integration models work with independently built React products.

| Model | Benefit | Obligation |
|---|---|---|
| Export a React page into the shell's tree | A single router and common providers can reach every page. | The page and renderer must [resolve the same React](https://react.dev/warnings/invalid-hook-call-warning#duplicate-react). Shared [context objects must also match](https://react.dev/reference/react/useContext). |
| Mount a product into a shell-owned DOM element | The product can keep its own React tree, providers and standalone development entry. | Pass navigation and settings explicitly. Dispose the [React root](https://react.dev/reference/react-dom/client/createRoot), listeners and subscriptions on exit. Shared dependencies can still be deduplicated. |

For the first release, use the second model. Keep React behind a small adapter that works in both standalone and hosted mode. Use the single-spa route lifecycle for registration and cleanup, and native ES modules for downloading. These are separate choices. A shell adapter can translate between the lifecycle library and a product interface like this one.

```ts
interface ShellContext {
  basePath: string
  apiBase: string
  location: URL
  navigate(to: string, options?: { replace?: boolean }): void
  onLocationChange(listener: (location: URL) => void): () => void
}

interface ProductModule {
  mount(container: HTMLElement, context: ShellContext): Promise<() => void>
}
```

The returned function disposes the root, subscriptions and outstanding work. Handle a navigation that finishes while a previous import is pending. Keep errors and retry controls inside the product area. Validate route changes with unsaved edits. Scope product CSS and give portals an explicit container so a product cannot accidentally restyle the host.

Use direct hashed URLs for entries. If the shell and products agree on compatible React versions, share the React runtime and renderer together through an [import map](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/script/type/importmap), including the JSX runtime and client entry. A long-lived fork can use a private, matched React pair. Keep business dependencies product-local. Revisit Module Federation if runtime negotiation of many shared dependencies becomes a measured need.

Only trusted releases can run inside this document. A DOM mount provides lifecycle control while [loaded scripts share the host's privileges](https://cheatsheetseries.owasp.org/cheatsheets/Third_Party_Javascript_Management_Cheat_Sheet.html). Authentication remains deferred. When added, filter the snapshot per session, keep personalized HTML private and [authorize every API request](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html).

## Backend runtime

The original evaluation below compared Go and Node. The [Python host comparison](shell-python.md#full-host-comparison) supersedes the runtime recommendation.

Choose **Go** for the first server. It needs to validate configuration, select a route, deliver HTML and serve the shell's assets. [Go embed](https://pkg.go.dev/embed) can package those assets into the binary. Use [context-aware HTML templating](https://pkg.go.dev/html/template) and keep product bundles in their own release artifacts. Node can remain a build dependency.

**Node.js with TypeScript** is also viable. [Node can run erasable TypeScript](https://nodejs.org/api/typescript.html), and [React's server APIs](https://react.dev/reference/react-dom/server) support streaming server-rendered React trees. Reconsider Node if rendering business pages on the server, running server-side JavaScript extensions or reusing substantial TypeScript logic becomes necessary. Embedding configuration in HTML requires none of these.

### Local measurement

A temporary same-machine comparison used synthetic data and two small servers on macOS arm64. Go 1.27.5 used `net/http`. Node 26.12.0 ran a TypeScript file with `node:http`. Both selected a prebuilt response by path, ignored the query string and returned identical 8,387-byte HTML containing 20 products, 80 routes and 40 navigation links.

| Concurrent HTTP clients | Go p50 | Go p95 | Node p50 | Node p95 |
|---|---:|---:|---:|---:|
| 1 | 33.5 µs | 45 µs | 28 µs | 38 µs |
| 16 | 147.5 µs | 287.5 µs | 118 µs | 226.5 µs |

These are medians of the per-run percentiles from six alternating runs per server and concurrency level. A Go client warmed each connection with 250 requests and timed 8,000 requests per run over loopback HTTP/1.1 with keep-alive, reading the complete body. Node had the lower median p95 here. The difference at 16 clients was 61 µs. These numbers describe only a warm routing and HTTP path. They exclude TLS, the gateway, authorization, personalization, compression, asset downloads, JavaScript and product data. Choose the runtime on maintainability and verify overall performance in the browser.

## Analytics as the first proof

Give the shell one owner for browser history. Products request navigation through a small interface with push and replace. A change within the active product updates its location in place. A switch to another product releases the old view. Keep the same route definitions in standalone and hosted development.

In the Analytics workspace, `apps/web/src/main.tsx` creates a standalone browser router. The first save in `apps/web/src/features/analytics/hooks/use-canvas-sync.ts` replaces the query string with the assigned canvas ID. Verify that `/analytics/dashboard` becomes `/analytics/dashboard?canvas=42` without remounting the editor or losing the assistant conversation. Back should return to the previous page in one step. Reloading the saved URL should open the same canvas.

The extracted Analytics web image currently serves its own index, uses `/api` and proxies to FastAPI through Nginx, including unbuffered assistant events. To preserve the [one ingress per workload](https://github.com/jakegill-harmonyai/shipyard/blob/main/internal/protocol/state.go) model, try these routes.

| Browser path | Handler |
|---|---|
| `/analytics/dashboard?canvas=42` | The shell's root ingress returns HTML for the deep link. |
| `/products/analytics/assets/<hash>.js` | The Analytics web workload serves an immutable chunk. |
| `/products/analytics/api/agent/turns` | The same web workload forwards the assistant stream to its private API. |

The [agent creates prefix routes](https://github.com/jakegill-harmonyai/shipyard/blob/main/internal/agent/ingress.go). Configure the product server to understand its prefix, including uploaded image URLs and lazy imports. An absent module must return 404. Reserve the SPA fallback document for navigation. Verify the exact gateway rules locally. The current standalone Nginx configuration needs this adaptation.

**Acceptance checks**

- A cold deep link makes zero browser requests for session, product manifests or route discovery before mounting. The network trace shows the matched page starting independently of the shell's JavaScript execution. No AI Search code downloads.
- A warm navigation preserves editor state on a query change, cleans up on exit, and does not download an already cached unchanged bundle again.
- A new product or fork appears with the same shell image digest. A broken release leaves the last good revision active. An old tab can still open a previously unused chunk.
- Disconnect the hub, restart the shell and open a bookmarked report. The local registry and assets are sufficient. Check both first paint and time to usable canvas under representative latency and CPU limits.
