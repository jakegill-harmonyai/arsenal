# Batch ingestion for Pipelines

**Proposal.** Show extraction and transformation in one lineage graph. Schedule and retry them independently. A successful sync produces a retained raw Iceberg snapshot that any number of downstream pipelines can reuse. Replaying a report then requires no access to the factory network.

The [connector model](#connector-model) covers scheduled reads and incoming batches. Access to external systems is read-only. Source writes, equipment control and streaming are deferred.

## What other platforms separate

| Reference | Platform behavior | What to adopt |
| --- | --- | --- |
| Foundry | [Data Connection](https://www.palantir.com/docs/foundry/data-connection/core-concepts) separates a configured source from a batch sync that writes to a dataset. It supports [full and incremental SQL Server syncs into Iceberg](https://www.palantir.com/docs/foundry/iceberg/syncs) and [external transforms](https://www.palantir.com/docs/foundry/data-connection/external-transforms) for custom access from code. | Let many syncs reuse one connection. Keep external reads in ingestion so downstream runs are reproducible. |
| C3 AI | Its [SQL Server integration](https://docs.c3.ai/docs/platform/8.12/topic/di-connector-mssql-jdbc) separates a database, table collection and row type. [SQL sources](https://docs.c3.ai/docs/platform/8.12/topic/configure-sql-sources) can use live access or ingestion. A [custom batch collection](https://docs.c3.ai/docs/platform/8.12/topic/di-custom-connector-expose) associates reusable code with a source type and extraction strategy. | Give each selected resource its own schema, extraction policy and progress. Our [Iceberg requirement](../../modules/ontology/PLAN.md#2-ingestion-and-replay) is a deliberate platform choice. |
| Airbyte | Its [source protocol](https://docs.airbyte.com/platform/understanding-airbyte/airbyte-protocol) separates configuration, connection checks, discovery and reads. Reads emit records and state. [Declarative connectors](https://docs.airbyte.com/platform/connector-development/config-based/low-code-cdk-overview) describe common HTTP behavior. | Standardize a small reader interface and let a shared writer manage durability. |
| Dagster | [Python asset definitions](https://docs.dagster.io/guides/build/assets/defining-assets) associate executable computations with named outputs and upstream dependencies visible in the asset graph. | Record dependencies during authoring so the UI and scheduler use the same graph. |

## Connector model

The [working configuration and API examples](../../modules/ontology/docs/connectors.md) cover the implemented subset. The examples below illustrate the broader design, including incremental modes and custom producers.

A **connector** is reusable software for one kind of integration. A **connection** is a named instance configured in one customer installation. Toledo and Detroit can use the same SQL Server connector with separate databases and credentials. Adding a table at Toledo usually requires only a new sync on the existing connection.

| Abstraction | What it identifies | SQL Server pull | PLC push |
| --- | --- | --- | --- |
| Connector | A versioned integration with a configuration schema and supported capabilities | SQL Server | Batch Ingestion |
| Connection | An endpoint or authorized producer and its local configuration | Toledo ERP | Toledo PLC collector |
| Resource | A named collection available through that connection, with its own schema | `dbo.ProductionOrders` | `temperatures` |
| Sync | The rule for bringing one resource into a raw dataset | Read changes every 15 minutes | Append accepted deliveries |
| Sync run | One execution of a particular sync revision | The 10:15 extraction | The run that lands batches 421–425 |
| Checkpoint | The sync’s committed progress | Last applied change version | Committed batch IDs and any sequence gaps |
| Raw dataset | The retained input available to mapping pipelines | `raw.production_orders` | `raw.furnace_temperatures` |

One connector can serve many connections. Each connection can expose many resources. Discovery alone imports nothing. An FDE selects a resource in a sync, and that sync owns writes to its raw table. Any number of pipelines can consume the same completed snapshot.

A **resource** identifies what the external system offers. A [source](https://github.com/jakegill-harmonyai/shipyard/blob/main/GLOSSARY.md#products-and-customers) identifies the records a mapping uses. For example, a binding selects columns from the retained `raw.production_orders` table. The SQL Server connection and its credentials stay with ingestion. An existing retained Iceberg table can also supply a mapping directly.

### Pull and push

The following YAML illustrates what the SDK or MCP would submit. It describes the proposed model and is separate from today’s pipeline binding format.

```yaml
connections:
  toledo_erp:
    connector: mssql
    version: "1.0.0"
    configuration:
      host: erp.internal
      database: manufacturing
      credentials: secret://toledo-erp
  toledo_plc:
    connector: batch_ingestion
    version: "1.0.0"
    configuration:
      producer: toledo-edge-01
      authentication: secret://toledo-edge

syncs:
  production_orders:
    connection: toledo_erp
    resource: dbo.ProductionOrders
    trigger: {schedule: "*/15 * * * *"}
    mode: incremental
    destination: raw.production_orders
  furnace_temperatures:
    connection: toledo_plc
    resource: temperatures
    trigger: on_delivery
    mode: append
    destination: raw.furnace_temperatures
```

For a **pull**, the spoke checks access, discovers resources where supported and invokes the reader with the selected resource and its checkpoint. SQL Server and REST API are the initial pull connectors.

For a **push**, the producer declares the resource schema and initiates delivery. The spoke validates the producer, connection, resource and schema revision before accepting a batch. A collector publishing both temperatures and pressures can use one connection with two resources and independent syncs. Structured Files uses the same delivery pattern for CSV, Excel and Parquet uploads.

### Two ways to customize acquisition

| Customer need | What the FDE builds | What the platform runs |
| --- | --- | --- |
| A proprietary ERP reachable from the spoke | A versioned reader implementing configuration, access checks, discovery where available and checkpointed reads | Shipyard delivers the [connector release](ontology-runtime.md#compute-runtimes-in-the-catalog). The spoke schedules it like any other pull connector. |
| A PLC reachable only from plant hardware | A collector in the language required by the device, with local polling, buffering and retries | The standard Batch Ingestion connector accepts deliveries. The collector runs independently on the device. |

With the second approach the customer-specific code lives in the producer. Replacing a PLC driver while preserving the producer identity and resource schema leaves the sync and downstream pipelines unchanged. The [PLC example](#plc-network) describes delivery and recovery.

### Persistence and ownership

| Location | Responsibility |
| --- | --- |
| Installed software inventory | `ConnectorDefinition` records the connector release, configuration schema, capabilities and executable reference. |
| Spoke PostgreSQL | `Connection`, `Resource` and `SyncDefinition` record local configuration, schema revisions and ingestion rules. Connections store secret references. |
| Spoke PostgreSQL | `SyncRun`, delivery receipts and `Checkpoint` record attempts, accepted deliveries and committed progress. Raw dataset metadata links a successful run to its Iceberg table UUID and snapshot ID. |
| Spoke object storage | Retain accepted uploads until processing and recovery requirements are met. Iceberg holds the raw dataset and its retained snapshots. |

A delivery receipt confirms durable custody of a batch. A successful sync run confirms that its data is available to mappings. A downstream pipeline run pins that snapshot and can retry independently. The [glossary](https://github.com/jakegill-harmonyai/shipyard/blob/main/GLOSSARY.md#batch-ingestion) defines these terms.

## What an FDE defines

Consider a plant investigating temperature excursions during production. The following names illustrate a proposed installation.

```text
Plant ERP       → Lots sync         → raw.lots                 ─┐
PLC collector   → Furnace readings  → raw.furnace_temperatures ─┤
Supplier API    → Spec revisions    → raw.specifications       ─┼→ Evaluate each lot → Excursions by shift
Shift workbook  → Shift calendar    → raw.shifts               ─┘
```

The transformation matches each reading to a furnace and lot interval, applies the specification in effect at the time and groups excursions by plant shift. The same lots snapshot can also feed the Production Lot object type. The collector only needs to understand the tags and the delivery contract.

## How each source enters

### Microsoft SQL Server

Reuse a connection to discover tables and views. Start with a consistent full snapshot of a selected relation. Refreshing a full export replaces the current contents while retaining earlier snapshots for replay. Group related tables under a common source snapshot when the business requires consistency across them.

For mutable tables with [SQL Server Change Tracking](https://learn.microsoft.com/en-us/sql/relational-databases/track-changes/work-with-change-tracking-sql-server) enabled, capture a baseline version with the initial load. On the next run, validate the previous version and read changed keys, current values and deletes under snapshot isolation. Apply changes by primary key. Rebuild the baseline if the checkpoint has expired. This gives the latest state per changed key. Preserving every intermediate change would require a separate history feed.

### Open-source connector options

**First implementation.** The [Python worker](../../modules/ontology/docs/connectors.md) uses open-source dlt for SQL extraction and for CSV and Parquet uploads. Excel uses openpyxl. Full refreshes were exercised with PostgreSQL, MySQL and SQLite. The SQL Server driver loaded successfully. Live SQL Server verification and performance testing remain open.

| Candidate | Existing capability | Fit for the spoke |
| --- | --- | --- |
| [dlt](https://github.com/dlt-hub/dlt) · Apache 2.0 | Its [SQL source](https://dlthub.com/docs/dlt-ecosystem/verified-sources/sql_database) supports Microsoft SQL Server. The [reader API](https://dlthub.com/docs/api_reference/dlt/sources/sql_database/__init__) supports bounded chunks and PyArrow tables. | First choice for ordinary batch reads. Test a full table, then a [stateless cursor range](https://dlthub.com/docs/api_reference/dlt/extract/incremental/__init__) with both bounds supplied by the worker. |
| [Apache Spark JDBC](https://spark.apache.org/docs/latest/sql-data-sources-jdbc.html) · [Apache 2.0](https://github.com/apache/spark/blob/master/LICENSE) | Spark can partition SQL Server reads using [Microsoft’s JDBC driver](https://github.com/microsoft/mssql-jdbc) under MIT. | For a spoke already running Spark, evaluate parallel reads on large tables. Bound concurrent connections and verify the source consistency requirement across partitions. |
| [Apache SeaTunnel](https://seatunnel.apache.org/docs/connectors/source/SqlServer/) · [Apache 2.0](https://github.com/apache/seatunnel/blob/dev/LICENSE) | A configurable batch SQL Server source supports table, query and partitioned reads. It also has an [Iceberg sink](https://seatunnel.apache.org/docs/connectors/sink/Iceberg/). | Evaluate as a separate execution engine if the installation needs its connector catalog. Before enabling direct writes, verify that the worker can reconcile SeaTunnel commits with sync runs. |

**Deletes determine the sync strategy.** A [cursor query](https://dlthub.com/docs/dlt-ecosystem/verified-sources/sql_database/configuration) over a reliable modification column can fetch new and updated rows. A hard-deleted row disappears from that query. Use full replacement for small mutable tables or read explicit deletion records. For larger tables requiring incremental deletes, evaluate a dedicated adapter for [SQL Server Change Tracking](https://learn.microsoft.com/en-us/sql/relational-databases/track-changes/work-with-change-tracking-sql-server). The packaged [dltHub SQL Server replication source](https://dlthub.com/docs/hub/ingestion/ms-sql) requires a commercial license.

**Airbyte licensing.** Airbyte’s [SQL Server source](https://docs.airbyte.com/integrations/sources/mssql) supports full refresh, incremental reads and change data capture including deletes. Its [connector metadata](https://raw.githubusercontent.com/airbytehq/airbyte/master/airbyte-integrations/connectors/source-mssql/metadata.yaml) specifies Elastic License 2.0. Keep it in the source-available category. [Airbyte’s FAQ](https://docs.airbyte.com/community/licenses/license-faq) explains its restrictions on managed access.

**Other sources.** Reuse dlt’s [REST configuration](https://dlthub.com/docs/dlt-ecosystem/verified-sources/rest_api/basic) for pagination and authentication and its [file readers](https://dlthub.com/docs/dlt-ecosystem/verified-sources/filesystem) for CSV and Parquet. Evaluate [openpyxl](https://openpyxl.readthedocs.io/en/stable/) for Excel workbooks. On the edge, [Apache PLC4X](https://github.com/apache/plc4x) supplies [industrial protocol drivers](https://github.com/apache/plc4x/blob/develop/THREAT-MODEL.md) such as Siemens S7 and Modbus. The collector still owns the site’s tag configuration, local buffering and delivery to the spoke.

### PLC network

The custom PLC collector is the reference example of an external producer. The FDE can implement the plant’s protocol and tag configuration in any language supported by the customer’s hardware. The platform supplies a versioned batch upload contract shared by all push connectors. A new driver or device should require no changes to the mapping engine.

#### Push from an edge device

AWS IoT SiteWise Edge separates [OPC UA polling at a configured interval](https://docs.aws.amazon.com/iot-sitewise/latest/userguide/opcua-data-acquisition.html) from [publishing Parquet batches to S3](https://docs.aws.amazon.com/iot-sitewise/latest/userguide/destinations-buffered.html). The gateway [continues collecting during outages and syncs after reconnection](https://docs.aws.amazon.com/iot-sitewise/latest/userguide/gateways.html). [Azure IoT Edge](https://learn.microsoft.com/en-us/azure/iot-edge/offline-capabilities) makes the retention limits explicit. Available disk and message expiry bound offline buffering. [Ignition’s store and forward system](https://docs.inductiveautomation.com/docs/8.3/platform/store-and-forward) also illustrates retaining records until a successful handoff.

```text
Plant network                  Customer spoke
PLC → collector → local disk → batch endpoint → durable inbox → raw.furnace_temperatures
                                                                   ↓
                                                       mapping and publication
```

1. **Register the source.** Via SDK or MCP, bind a producer identity to an approved connection, schema revision and sync. The spoke determines the destination. The collector can submit batches only for its assigned source. Keep PLC access read-only and local. Initiate uploads from the plant over a site-approved path, consistent with [NIST guidance on OT network segmentation](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-82r3.pdf). The Shipyard hub stays outside the data path.
2. **Collect locally.** For example, poll approved tags every second, persist readings to disk and close a batch every minute. Choose rates with the plant operator. Preserve the original tag, typed value, quality, units if known, observation time and any distinct source timestamp. Include collector and configuration revisions so later changes are traceable. Mapping a tag to a furnace or production lot happens downstream.
3. **Deliver reliably.** POST the sealed batch to the spoke over HTTPS. Include the resource name, a stable batch ID, a per-resource sequence number, time window, schema revision, row count and payload checksum. Keep unacknowledged batches across restarts. Return a durable receipt only after storing the immutable payload in spoke object storage and committing a unique receipt and pending work in PostgreSQL. On retry, return the existing receipt for the same connection, producer, resource and batch ID with identical content. Reject conflicting reuse. A receipt transfers responsibility for retention to the spoke.
4. **Publish raw data.** The worker can combine several deliveries into one extraction to avoid small files. Persist the extraction’s batch membership before writing. Record the resulting Iceberg snapshot against those receipts after the commit. Only completed snapshots may trigger downstream mappings. Track missing sequence ranges separately from the highest number received so late uploads can close gaps.
5. **Inspect health.** Pipelines should distinguish the latest observed sample, latest durable receipt and latest committed snapshot. Show missing polls, delayed batches and rejected payloads separately. A disconnected device can replay queued readings within its disk budget. Surface buffer exhaustion as a gap. A power failure or a lost PLC connection may leave unobserved intervals that require an independent history source to recover.

The collector is independently deployable. A customer can supply their own implementation. Where the hardware supports a managed runtime, Shipyard could distribute a versioned image. Device management is a separate capability from accepting data. An SDK or MCP edit to the pipeline does not issue commands to equipment.

#### Pull from an existing historian

When a site already records the required signals, the spoke can pull from a site-approved historian or gateway. [Foundry's PI connector](https://www.palantir.com/docs/foundry/available-connectors/pi) reads PI Web API data over time windows. [Ignition](https://docs.inductiveautomation.com/docs/8.3/ignition-modules/tag-historian) records values, timestamps and quality according to tag history settings. [OPC UA Historical Access](https://reference.opcfoundation.org/specs/OPC-10000-11/6) also supports retrieving recorded values where the server implements it.

A read-only worker with plant network access requests a tag set over a bounded interval. Preserve source timestamp, tag identity, value, quality and units where available. Revisit a recent interval for late corrections and replace that window or deduplicate using source identity. A current-value endpoint only supports sampling. A missed excursion between polls cannot be recovered without recorded history.

### External APIs

Configure a reusable HTTP reader with endpoint, authentication reference, record path, pagination, retry limits and rate limits. Keep [pagination](https://docs.airbyte.com/platform/connector-development/connector-builder-ui/pagination) within a request sequence separate from [incremental progress](https://docs.airbyte.com/platform/connector-development/connector-builder-ui/incremental-sync) across runs. Prefer a durable change token. Where supported, query a bounded update interval with overlap and deduplicate by source key and revision. Reconcile deletions separately if the API omits them.

### CSV, Excel and structured files

[Foundry](https://www.palantir.com/docs/foundry/compass/manually-upload-data) supports manual uploads of tabular files. [C3 file collections](https://docs.c3.ai/docs/platform/8.12/topic/di-configure-source-collection) configure parsing, including Excel workbooks.

Accept an SDK upload or managed file drop into spoke object storage. Pass the immutable file reference to the sync. Record its checksum, parser revision, delimiter or sheet and range, headers and expected types. An upload supplies data to an existing definition. Reject incompatible files with diagnostics and retain the original for reprocessing. Declare whether each delivery replaces a full calendar or adds new rows. Deduplicate retries by delivery ID.

## How the platform executes the graph

1. **Install readers or register producers.** For pull connectors, provide a common Python interface for describing configuration, checking access, discovering resources and reading batches from a supplied checkpoint. Evaluate existing [SQL readers](https://dlthub.com/docs/dlt-ecosystem/verified-sources/sql_database) and [REST readers](https://dlthub.com/docs/dlt-ecosystem/verified-sources/rest_api/basic) behind that interface. Reserve custom Python for a protocol or extraction rule the existing readers cannot express. Package custom code as a reviewed, versioned artifact. Reuse one release across many connections and jobs. For push connectors, validate the producer against the batch contract.
2. **Author a revision.** Both the SDK and MCP call the same spoke API. Validate typed nodes, edges, input schemas, runtime references, schedules and freshness requirements. Save a complete immutable graph revision and update its active pointer in a PostgreSQL transaction with an expected revision check. Reference executable artifacts by digest. The API pins the revision when it enqueues work.
3. **Land a batch.** Allocate a stable extraction ID. A spoke worker records the proposed next checkpoint for a pull or the exact delivery IDs for a push against the extraction ID without advancing progress. The platform writer tags the [Iceberg commit](https://iceberg.apache.org/docs/1.10.0/reliability/) with that ID. An Iceberg table commit and a PostgreSQL transaction are separate. After verifying the commit, atomically record its table UUID and snapshot ID, advance the checkpoint or mark the deliveries committed, and enqueue eligible work in PostgreSQL. Give each raw table a single sync owner and fence concurrent writes. After a crash, reconcile the existing commit by extraction ID before retrying a write.
4. **Run downstream.** Resolve only completed inputs recorded in the ledger. Pin the exact snapshot set, mapping revision and runtime. Hold back dependent runs until all required inputs meet their freshness or consistency rules. Independent systems may have different cutoffs. A failed mapping can retry from its pinned inputs without moving the source checkpoint. An expired input must fail replay explicitly.
5. **Render lineage.** Show connection, resource, sync, raw table, transformations and outputs in the existing read-only Pipelines graph. Selecting a run reveals the actual inputs and extraction times. Keep published analytical results in [Ontology → Datasets](../architecture/ontology.md#datasets-and-the-ontology), next to the business types and relationships.

## Implementation status

The [reader module](../../modules/ontology/apps/api/src/ontology/connectors.py) supports PostgreSQL, SQL Server, MySQL, SQLite and structured files. Operators install connections and approved resources in the [registry](../../modules/ontology/apps/api/examples/registry.connectors.yaml). FDEs register immutable syncs through the spoke API. SQL refreshes can run on demand or at a fixed interval. An upload queues a file refresh. Each sync owns one new raw table.

[Managed inputs](../../modules/ontology/apps/api/src/services/ontology/ingestion/inventory.py) resolve to the last completed PostgreSQL checkpoint. [Integration tests](../../modules/ontology/apps/api/tests/api/test_ingestion.py) cover duplicate requests, recovery between the Iceberg and PostgreSQL commits, failed replacements and replay of a mapping against its original input.

A SQL sync can [load only new rows](../../modules/ontology/docs/connectors.md#load-only-new-rows) from a table that only gains rows. Incremental reads of changed or deleted rows, custom edge deliveries, the SDK and MCP authoring workflow and automatic downstream triggers remain future work. FDEs coordinate additional reader implementations with platform engineering.
