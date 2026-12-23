# Python for the Shell host

**Decision.** Shell now serves the React host with Starlette, [Uvicorn](https://uvicorn.dev/installation/) and Jinja. This gives all three platform backends one language and Python toolchain. Products retain their public SDK, independent builds and HTTP interfaces. The [initial comparison](#local-measurements) measured the document response alone. The [full host comparison](#full-host-comparison) includes startup, browser checks and concurrent proxy traffic.

## Where composition happens

1. [Load](../../modules/shell/apps/api/src/activation.py) the pinned web manifests before serving the workspace. Use [Starlette lifespan](https://starlette.dev/lifespan/) for startup. Validate route ownership, the home route, SDK versions and asset paths together.
2. Compile one Jinja template. For each route, render the navigation and route data as workspace JSON alongside the import map, styles and module preloads. Use HTML autoescaping and [`tojson`](https://jinja.palletsprojects.com/en/stable/templates/#jinja-filters.tojson) for JSON in script tags. Prepare identity and gzip bytes once per revision. Publish the complete route table together. Keep the last valid revision if a reload fails.
3. Match the requested path and return the prepared bytes, preserving the revision, encoding and cache headers. The first response lets the browser start loading the selected React entry immediately. The products still render their own UI. If access becomes personalized, isolate prepared data by authorization scope before serving it.
4. Keep one worker per container initially. A reload must reach every worker or replica before the revision is considered active.

FastAPI can use the same design with a [direct Response](https://fastapi.tiangolo.com/advanced/response-directly/). Its typed API layer would be useful if Shell grows a management API. Today the document route needs a byte response and the platform already uses Starlette through FastAPI.

## Local measurements

On 23 December 2026, the two-product demo returned a 3,542-byte HTML document, 1,080 bytes compressed. The Python prototypes served the exact Go response bodies for the test route, with matching cache, encoding and revision headers.

| Server | p95 with one client | p95 with 16 clients |
| --- | ---: | ---: |
| Original Go host, `GOMAXPROCS=1` | 0.037 ms | 0.269 ms |
| Starlette | 0.054 ms | 0.550 ms |
| FastAPI | 0.071 ms | 0.906 ms |

These are medians of three runs per configuration on an Apple M5. One Uvicorn worker used uvloop and httptools. A Go HTTP client requested `/inspections/record?id=42` over loopback with persistent connections, read each gzip body to completion and issued 250 warmup requests per client. Each run measured 3,000 requests with one client or 8,000 with 16 clients. Server order rotated between runs. All three met the [local 10 ms p95 target](../architecture/shell.md#acceptance-criteria).

Separately, a compiled Jinja template rendered identical HTML from the resolved demo data. Rendering plus gzip level 6 took about 0.036 ms per route at p95 across three runs of 8,000 iterations. This excludes manifest retrieval and validation.

## Full host comparison

The Go and Python hosts served byte-identical uncompressed HTML for five URLs covering home, both products, a query and a nested inspection record. The matched page and lazy entry started loading before the React host executed. Chrome measured 94,542 bytes of compressed host JavaScript. No extra manifest or workspace request was needed.

| Local measurement | Go | Python |
| --- | ---: | ---: |
| Warm document p95 | 0.219 ms | 0.474 ms |
| Warm document requests per second | 122,057 | 56,765 |
| Process launch to ready, median | 20.76 ms | 162.86 ms |
| New inspection heading visible, median | 822.5 ms | 817.5 ms |
| Streaming first byte p95 | 3.53 ms | 5.26 ms |
| Streaming completion p95 | 569.61 ms | 570.61 ms |
| 8 MiB upload completion p95 | 35.23 ms | 43.10 ms |
| Sampled resident memory during uploads | 19.3 MiB | 65.2 MiB |

The same machine and one worker per host were used. Document timings use the 16-client method above on the running hosts. Launch times cover three process starts in file mode through a successful `/readyz` request. Browser timings cover ten fresh Chrome contexts per host in alternating order, from navigation to Playwright detecting the visible heading. Polling limits precision. These values do not measure field LCP or INP.

For the proxy comparison, both hosts discovered the same local product. Sixteen concurrent clients each received 64 chunks of 16 KiB paced 8 ms apart, then a separate batch of sixteen clients each uploaded 8 MiB to a reader that acknowledged the complete body. Figures are medians of three runs. Memory is the median of sampled peaks for each running host process. These measurements exclude TLS, the Kubernetes gateway and production workloads.

Both hosts met the 10 ms warm document target. Python has less throughput headroom, higher memory use and a longer startup. Keep readiness tied to manifest activation and size deployments from actual concurrency and stream duration.

Run `make test-shell` from the platform root for [validation and recovery tests](../../modules/shell/apps/api/tests/test_workspace.py), [live proxy checks](../../modules/shell/apps/api/tests/test_hosted.py) and [Chrome checks](../../modules/shell/apps/web/verify.mjs). Run `make test-products` for a disposable deployment with Registrar, Ontology, Analytics and Explorer.
