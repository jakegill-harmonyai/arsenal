# Choosing a runtime for ontology mappings

**Every mapping pipeline starts from raw Apache Iceberg tables on object storage.** This is the shared input contract. A deployment chooses its object store, Iceberg catalog, execution engine and serving databases. Products consume versioned business definitions and can use any language.

**Decision.** Python is the runtime for the ontology service. It validates the [metamodel](../architecture/ontology-metamodel.md), plans mapping runs and coordinates commits. The service can call native libraries and independent execution engines through Python interfaces.

**Runtime support.** The Shipyard Catalog will provide versioned compute runtimes. The data layer selects and uses them through bindings in each spoke. Distributed execution belongs in the design from the first version. DuckDB with PyIceberg and Arrow is the proposed local implementation. Apache Spark is the first distributed example. Publish validated tables back to Iceberg. Ontology can add serving indexes when measurements justify them.

## Compute runtimes in the Catalog

Shipyard manages the installed runtime. The data layer manages each execution. The Shipyard Catalog describes deployable software. The Iceberg catalog resolves tables and snapshots.

| Responsibility | Example for a distributed inspection report |
| --- | --- |
| Catalog release | Pin a tested combination of Spark, the Iceberg connector, Python dependencies and images. Declare supported operations and input formats. |
| Spoke installation | Make the runtime available to approved pipelines. Bind its identity, storage access, resource limits and submission settings locally. |
| Pipeline definition | Declare the operations and data guarantees it needs. Declare a specific engine when the implementation depends on it. |
| Runtime binding | Select a compatible installed runtime for the workload. Several pipelines can share it. |
| Pipeline run | Record the resolved release, operation versions, input snapshots, job ID, attempts and output snapshots. |

The same inspection report can use DuckDB for a small refresh and Spark for a historical rebuild if both implementations pass the [same acceptance cases](../architecture/ontology-metamodel.md#acceptance-cases). Compare them on identical snapshots, including an assignment change exactly at completion and several orders for one failed check. A PySpark-only transformation requires a compatible Spark installation. If none exists, flag the affected pipeline and keep unrelated capabilities available.

### A Spark run in the spoke

1. The Python service resolves the runtime binding, checks availability and pins the inputs. It submits a versioned job with a stable run ID and Iceberg references.
2. One deployment option is [Spark on Kubernetes](https://spark.apache.org/docs/latest/running-on-kubernetes.html). A driver starts executor pods for the application. Spark reads [the selected Iceberg snapshots](https://iceberg.apache.org/docs/latest/spark-queries/) directly and writes candidate outputs in the spoke. The data stays out of the hub and the Python coordinator.
3. The data layer tracks the job, supports cancellation and reconciles an interrupted submission before retrying. It validates candidate results before publishing the complete revision once. A failed run leaves the previous revision available with its freshness visible.

Install a runtime once and submit many runs against it. Keep temporary Spark pods in a dedicated compute namespace so the Shipyard agent can continue managing the declared workloads independently. Upgrade the runtime through a Shipyard revision. Pin active runs to their resolved release and drain them before retiring it.

### A Python pipeline in the spoke

**Decision, 29 December 2026.** Kubernetes runs the image of a [pipeline written in Python](../../modules/ontology/README.md#pipelines-written-in-python). The service checks and stages the inputs, and validates the result before publishing it. The image gets no network, credentials or access to the service.

The Kubernetes runner is not built yet. The service can start these images only with Docker, for development on one machine. A customer's local setup must not shape how Ontology runs pipelines.

### Current implementation gap

Shipyard's [release constraints](https://github.com/jakegill-harmonyai/shipyard/blob/main/docs/deployment-policy.md#compatibility) check specific product versions on direct workload dependencies. Once packaged, a Spark product can satisfy a direct dependency. The current release schema cannot express a choice among compatible engines. Keep a pipeline's optional compute dependency scoped to that pipeline. Making the ontology service itself depend on Spark would block local-only deployments.

The [ontology service](../../modules/ontology/README.md) loads a local runtime inventory, stores binding revisions and queues runs in PostgreSQL. Its DuckDB and Spark Connect adapters can use the same retained Iceberg inputs. The two-engine compatibility tests require a configured Spark endpoint. Shipyard runtime provisioning, multi-node testing on object storage and remote job reconciliation remain open.

## One pipeline in a spoke

1. **Land raw inputs.** Capture published records from databases, APIs and files in source-shaped Iceberg tables. Preserve source keys, extraction batch, source position where available, event time and ingestion time. Distinguish complete extracts from incremental changes. Carry corrections and deletes explicitly for change feeds. Preserve original files separately where byte-for-byte replay matters.
2. **Reuse suitable Iceberg sources.** An existing Iceberg table can itself be the raw input when its owner guarantees access, history and compatible semantics. Otherwise ingest a retained copy. A folder of Parquet files needs an ingestion step before mapping.
3. **Select the inputs for one run.** For V1, resolve logical names through an [Iceberg REST catalog](https://iceberg.apache.org/docs/latest/rest-protocol/). Record the catalog, table identifier, table UUID and snapshot ID for each input, plus the mapping revision, execution version and relevant source checkpoints. An [Iceberg snapshot](https://iceberg.apache.org/spec/) describes one table. For related outputs such as inspections and checks, require a common completed export or a documented consistency rule. Refuse incomplete inputs.
4. **Execute the mapping.** Compile the FDE's declarations into operations such as projection, conversion, key lookup, effective-dated join and aggregation. Resolve the responsible site at completion and reject ambiguous matches. Validate keys and grain before publishing the result.
5. **Publish a revision.** Commit derived tables, validate the results, then publish one revision referencing the complete output snapshot set. Consumers use that revision. A partial failure leaves the previous revision visible. Products [read each result over HTTP](../architecture/ontology.md#http-between-products-and-ontology). Ontology owns any serving tables and reports which revision it serves. A rebuild must never initiate an operational action.

Preserve the snapshots and files required for the agreed replay window. [Snapshot expiration and file maintenance](https://iceberg.apache.org/docs/latest/maintenance/) must respect that window. A missing snapshot should fail replay explicitly. Advance ingestion checkpoints only after a successful commit and reconcile the batch identity on retry to avoid duplicate appends.

## What stays portable

| Concern | Contract | First implementation |
| --- | --- | --- |
| Storage | Iceberg table identity and retained snapshots | Parquet data files, Iceberg v2, S3-compatible storage and a REST catalog |
| Mapping | Typed operations, keys, cardinality, time semantics and measures | Python validates declarations and builds a logical plan |
| Execution | Consume pinned inputs and produce validated relations with declared grain | PyIceberg scans projected columns into Arrow batches, DuckDB executes joins and aggregates |
| Serving | Versioned results, freshness and access patterns | Ontology-managed Iceberg tables with optional indexes in Ontology’s PostgreSQL database |

Keep object paths, credentials, SQL dialects and Python classes out of customer mappings. Compile only the operations V1 needs. Each runtime translates supported operations into its own execution plan. Treat unsupported operations as a compatibility error before starting work.

## Iceberg reader compatibility

[PyIceberg](https://py.iceberg.apache.org/api/) supports snapshot selection and streaming Arrow batches. [DuckDB](https://duckdb.org/docs/2.0/guides/python/import_arrow) can query Arrow data in process. This lets one worker implement catalog operations and analytical transformations with no per-record Python mapping loop. Pass filters and field selections explicitly to the scan. Inspect actual memory, spill and bytes read for each workload.

[Iceberg Go](https://go.iceberg.apache.org/api.html) supports pinned scans and Arrow records too. One important difference for externally managed tables is [equality delete support](https://iceberg.apache.org/status/). These files mark rows deleted by matching column values. The Go reader supports them. [PyIceberg](https://py.iceberg.apache.org/reference/pyiceberg/table/) rejects them. Check the actual table features before activating a binding. For inputs that require this feature, choose a compatible reader or executor and verify that deleted records stay deleted. Never bypass Iceberg metadata by scanning the underlying files directly.

## CPU-intensive operations and Python wrappers

A Python wrapper can construct an expression, pass a batch to a library or submit a job to a service. The operation's declared inputs and outputs stay the same across implementations. Keep the amount of work at each call large enough to justify the cost of moving data and invoking code.

| Work | Preferred implementation | Example |
| --- | --- | --- |
| Relational or mathematical expression | Have Python build a query once and let the executor evaluate it | Join inspections to effective assignments or compute a sensor vector's magnitude |
| Custom calculation on independent rows | Pass typed arrays to a Python wrapper over a compiled library | Apply an instrument vendor's calibration algorithm |
| Calculation across rows | Declare partition keys, order, window and output grain. Run one complete group or carry state across batches | Calculate a frequency spectrum for each machine and time window |
| Independently deployed computation | Submit one job per partition or run through a Python client | Use an existing Go solver or a GPU model service |

In standard [CPython 3.13](https://docs.python.org/3.13/library/threading.html#gil-and-performance-considerations), the global interpreter lock limits parallel execution of Python bytecode within one interpreter. A per-record loop also pays for converting values and calling Python repeatedly, even on a single core. Async I/O can overlap network waits. For computation, use native engines and libraries first. Many [NumPy operations](https://numpy.org/doc/stable/reference/thread_safety.html) release the lock. Use [separate processes](https://docs.python.org/3.13/library/concurrent.futures.html#processpoolexecutor) for substantial pure Python work after accounting for serialization and memory. Coordinate process counts with engine thread counts in the spoke.

### Integration contract

For V1, expose named, versioned operations to mappings. Define the input types, units, missing-value policy, keys, output grain and determinism. An FDE selects an operation and binds fields. Platform or product engineers supply its implementation. A Python package can wrap a compiled library, including a custom [Rust extension](https://pyo3.rs/main/). Keep the implementation and its dependencies pinned for each run.

For example, `vibration.spectrum@1` could require one uniformly sampled sequence per device and time window. The Python wrapper checks sample spacing and calls a native signal processing library. It returns one result per device, window and frequency bin. An Arrow batch can split a window. A scalar function that runs independently on each batch would give the wrong spectrum.

Use a separate service when the computation needs independent deployment, isolation or hardware. A Python client can submit retained Iceberg input references, a partition, the operation version and a stable request ID. The service returns a job ID and, on completion, an output snapshot reference. Validate the resulting schema and keys before publishing. Reuse the request ID on retries. For an external API whose responses can change, capture its response as raw Iceberg data with provenance and replay the stored response. Keep network calls and business actions outside SQL functions.

### Local CPU comparison

I computed the mean of `sqrt(x*x + y*y + z*z)` over one million synthetic three-axis sensor readings. Python submitted each query to DuckDB. The three versions returned identical magnitudes for every reading. All three also propagated a missing input as null.

| Implementation | Median wall time | Range |
| --- | ---: | ---: |
| SQL expression evaluated by DuckDB | 2.44 ms | 2.30–2.71 ms |
| Python wrapper calling PyArrow compute on batches | 14.60 ms | 13.88–17.54 ms |
| Python callback on each row | 101.69 ms | 100.39–117.66 ms |

The [DuckDB Python function API](https://duckdb.org/docs/2.0/clients/python/function) accepts both scalar callbacks and Arrow batches. The batch function used [Arrow compute](https://arrow.apache.org/docs/python/compute.html) for multiplication, addition and square root. This example favors compiling the expression to SQL. Batching is useful for custom algorithms without an equivalent engine operation.

The following is the measured Python wrapper. DuckDB passes three arrays per call when the function is registered with `type="arrow"`. The multiplication, addition and square root operate on whole columns.

```python
import pyarrow.compute as pc


def magnitude(x, y, z):
    xy_squared = pc.add(pc.multiply(x, x), pc.multiply(y, y))
    return pc.sqrt(pc.add(xy_squared, pc.multiply(z, z)))
```

**Scope.** macOS arm64, CPython 3.13.17, DuckDB 2.0.1, PyArrow 26.0.1, one DuckDB thread, in-memory doubles. Nine measured runs per implementation followed a warmup, rotating the execution order. Timings cover query execution through fetching the mean. The comparison changes both the callback frequency and the arithmetic implementation. It excludes Iceberg I/O and measures neither remote services nor a production pipeline.

## Local Iceberg check

A disposable [SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/SeaweedFS-Iceberg-Catalog) 4.57 instance supplied a REST catalog and S3-compatible object storage. Python 3.13.17, PyIceberg 0.12.0, PyArrow 26.0.1 and DuckDB 2.0.1 ran in a second container on the same isolated Linux arm64 network. The test used synthetic Iceberg v2 tables. No consumer application or PostgreSQL instance participated.

- **Replay.** One inspection had two failed checks at North. A second inspection at the exact depot handoff added one failed check at South. Running the original input snapshot IDs again reproduced the North-only report after both input tables had advanced.
- **Aggregation.** The larger fixture used 100,000 inspections, 200,000 checks and 20,000 assignments. Each run resolved three raw tables, selected the pinned snapshots, scanned the required columns and computed daily counts by site. All 500 groups matched independently calculated counts. A separate write and read of the derived Iceberg table verified all 500 groups again.
- **Timing.** With DuckDB configured for two threads, the median was **25.41 ms** over eight warm runs after one warmup, ranging from 22.50 to 31.87 ms. This includes catalog reads, projected scans and aggregation into an in-memory result. It excludes ingestion, snapshot selection, result verification and output publication. The test used a small number of local files and a single client. It establishes feasibility. It gives no comparison with a Go-based Iceberg implementation or a remote deployment.

Before choosing production refresh targets, measure end-to-end ingestion and publication, file counts, object requests, bytes scanned, memory use and concurrent reads. Include late changes, deletes, small files, a failed publication and replay after maintenance.

## Earlier PostgreSQL comparison

The following experiment measured a direct PostgreSQL transfer. It is relevant to individual PostgreSQL adapters. It does not exercise the raw Iceberg pipeline.

I compared two clients relaying binary [PostgreSQL COPY](https://www.postgresql.org/docs/18/sql-copy.html) data between separate databases on one instance. The fixture contained 100,000 inspections and 200,000 check results. The destination already held 20,000 historical depot assignments. Each client then submitted identical SQL to count failed checks per inspection, match the depot at completion and insert totals by site and day.

| Rows moved | Client | Transfer, ms | Mapping SQL, ms | Both stages, ms |
| ---: | --- | ---: | ---: | ---: |
| 300,000 | Go with pgx | 39.84 | 29.55 | 68.99 |
| 300,000 | Python with Psycopg | 102.75 | 29.82 | 132.44 |
| 3,000 | Go with pgx | 2.81 | 1.59 | 4.39 |
| 3,000 | Python with Psycopg | 3.49 | 1.52 | 5.07 |

Values are independent medians. For the full batch, the Python client took about 63 ms longer across both stages. For the small batch, the difference was 0.68 ms. All 500 full-batch groups and all 50 small-batch groups matched independently computed counts on every run. These numbers describe these client implementations on local synthetic data. A faster refresh helps data freshness. It does not directly speed up dashboard queries against published tables.

**Method.** PostgreSQL 18.7 on Linux arm64 in Docker, local loopback, one warmup per client, then eight full batches or twenty small batches per client, alternating which ran first. Go 1.27.5 with pgx 5.13.0 used a buffered writer and a pipe between goroutines. Python 3.13.18 with Psycopg 3.3.10 binary used a synchronous loop over raw chunks. Both buffered about 64 KiB at a time and used persistent connections. The SQL used 64 MiB of work memory with JIT and parallel query disabled. Each test loaded empty staging tables. The small batch used indexed source filters for the last 1,000 inspections and their 2,000 results. It computed those groups in isolation.

**Limits.** Timings cover the two table transfers and the report insert. They exclude connection setup, contract compilation, consistency checks, merging changes into existing tables, handling corrections and deletes, and publishing a revision. No concurrent workload or network between hosts was simulated. An incremental refresh needs a reliable change feed or checkpoint plus a strategy for late corrections and deletes. An ID cutoff alone would miss edits to earlier records.
