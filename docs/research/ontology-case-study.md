# Ontology case study — one inspection product, two customers

**Recommendation.** Keep the platform's vocabulary for defining contracts stable. Let an FDE bind customer data to those contracts through configuration. Have the platform produce typed PostgreSQL tables or views for the queries the products actually run. A new customer should be able to use an existing product without modifying its schema, writing a migration or tuning an index.

This is a design study for [ontology and application write-back](../architecture/ontology.md). The vendor examples describe documented behavior. The proposed design and the PostgreSQL measurements are our own.

## The same workflow in two businesses

A manufacturer inspects production batches and records nonconformances. A fleet operator inspects vehicles and opens work orders for failed brake checks. Both use the same Inspections release. Both want to know how many inspections failed at each site last month. The fleet operator also needs the list of failed checks that still have open work.

One vehicle was inspected at North Depot, then moved to South Depot. It failed two checks. Three orders are open against that inspection, all linked to the first check. A correct answer attributes **one failed inspection, two failed checks and three open orders** to North Depot. **One check** has open work. The current location of the vehicle is a separate question.

Two decisions determine whether this works. The contract must say which site matters and when. The query must preserve what one row represents, also called its grain.

## How other platforms handle the problem

### Palantir Foundry

Palantir uses a composite maintenance example, Titan Logistics, to show how a scheduling decision flows from the Ontology to a maintenance system of record. The paper identifies Titan as a fictional enterprise drawn from several deployments. [Titan Logistics maintenance example](https://www.palantir.com/assets/xrfr7uokpv1b/4mSNoWcwpgo5G8lRmBSnbk/2d33af8f6c717377197aae56d683f82d/Connecting_AI___Machine_Learning_with_Operations.pdf#page=13).

Foundry lets different object types satisfy one interface by mapping local properties, links and actions. Its search options expose a real tradeoff. A searchable interface can query across all implementations and supports up to 90 implementing types. A non-searchable interface supports up to 5,000 types and requires the caller to select concrete types first. Object Storage v2 separates indexing from query execution. [Interface implementation](https://www.palantir.com/docs/foundry/interfaces/implement-interface), [search scope](https://www.palantir.com/docs/foundry/interfaces/interface-overview) and [object backend](https://www.palantir.com/docs/foundry/object-backend/overview).

**Application to Inspections.** Both vehicles and batches can implement `Inspectable`. Bind each installation to its allowed subject types. Opening a known vehicle should resolve one reference directly. Offer search across every implementing type only when a workflow needs it. Those two limits describe Foundry's search behavior. They are useful evidence for making query scope explicit.

Foundry also documents that an external write can succeed before the ontology edit fails. Keep each work request independently recoverable. Work Orders should return the same order if a caller retries a request after losing its response. [Write-back failure behavior](https://www.palantir.com/docs/foundry/action-types/webhooks).

### C3 AI

C3 reports a reliability deployment covering 13,500 assets across two refineries. The workflow spans anomaly detection, case management, investigation and work requests. This is a vendor-reported customer example. It provides no comparable query plans or latency figures. [Refinery case study](https://www.c3.ai/customers/refinery-unlocks-1m-pages-of-institutional-knowledge-with-agentic-ai).

C3 application packages can publish canonical input types. Integrators map enterprise sources into them. Entity types default to SQL persistence, with PostgreSQL used in shared environments. Developers can specify composite indexes on entity types and the platform creates those indexes. Connector write support is optional. [Source mappings](https://docs.c3.ai/docs/platform/8.12/topic/di-data-map-transform-source), [SQL persistence](https://docs.c3.ai/docs/platform/8.12/topic/di-pg-database), [index declarations](https://docs.c3.ai/docs/platform/8.12/topic/database-indexes) and [connector writes](https://docs.c3.ai/docs/platform/8.12/topic/di-custom-connector-writeback).

**Application to Inspections.** The FDE identifies where the fleet number and depot code come from. Product engineers specify that users need recent inspections for a subject. The platform can build and test the corresponding index. Each application still owns its transactions and publishes selected facts back to the mapping layer.

### Snowflake, dbt MetricFlow and Cube

These systems provide useful precedents for answering analytical questions. The write-back workflow still needs an application to validate and commit a change.

| System | Documented approach | Decision for our case |
| --- | --- | --- |
| Snowflake semantic views | A [logical table can wrap SQL](https://docs.snowflake.com/en/user-guide/views-semantic/inline-view). The [query rules](https://docs.snowflake.com/en/user-guide/views-semantic/querying) restrict finer breakdowns and define how to deduplicate declared many-to-many relationships within each group. | An inspection can count once under each failed question. Recompute the overall distinct total from the underlying facts. Adding the groups could count it twice. |
| dbt MetricFlow | [Declared entity keys guide join selection](https://docs.getdbt.com/docs/build/join-logic). A foreign key can reach a primary key. The reverse traversal can multiply rows and is restricted. | Allow a result to look up its parent inspection. Require an explicit aggregation or existence test when following an inspection to its results. |
| Cube | [Pre-aggregations](https://docs.cube.dev/docs/pre-aggregations) can serve compatible queries at a coarser grain. [Indexes on summaries](https://docs.cube.dev/docs/pre-aggregations/indexing-pre-aggregations) follow common filters and grouping. | Daily counts by site can answer a monthly trend. Keep details for drill-down. Current work order status needs a separate freshness policy. |

## Which schema changes?

| Layer | Owned by | What changes for a new deployment |
| --- | --- | --- |
| Platform model | Platform engineers | The definitions of type, property, key, relationship, measure, action and binding stay stable across customers. |
| `ApplicationRequirements` | Product engineers | A version declares required fields, meaning, units, grain, cardinality, freshness and operations. New required semantics warrant a new version. |
| Customer configuration | FDE | Bind sources, resolve identities, choose local types and map properties, relationships and actions. Optional local facts can extend the model without changing shared contracts. |
| Physical database | Platform in the spoke | Generate or select typed views, tables, constraints, indexes and summaries from validated bindings. Rebuild affected data when a mapping changes. |

A distinction matters here. Mapping a new source to an existing type is configuration. Introducing a genuinely new concept still requires someone to define its meaning. That definition can be local to a customer. If a new source only contains current depot assignments, an FDE cannot infer the depot at inspection time from it. Reject the historical metric until completion records or effective-dated history supply the required evidence.

### Minimum vocabulary for a first version

- **Interface and type.** Name a versioned capability and the concrete business types that satisfy it. An application can require `Inspectable@1` without enumerating every possible subject.
- **Property and key.** Declare the value type, nullability, unit and stable identity. A change of display label must preserve saved queries.
- **Relationship.** Declare endpoints, key pairs, cardinality and any effective time interval. Distinguish a current relationship from a historical one.
- **Measure.** State what one row represents, what qualifies, how values combine, the time basis and the permitted breakdowns. Record when a total needs recomputation.
- **Source binding and action binding.** Map an input or output to a source with an owner and freshness requirement. Separately bind a requested operation to its owner and retry policy.

Store these definitions as versioned metadata. Keep customer records in the relations the definitions describe. For the first proof, support direct field mappings, key lookups, unit conversions and effective-dated lookups. A genuinely new transformation may need a source adapter. A new required business meaning belongs in a reviewed contract revision.

### What the FDE would supply

The example uses illustrative names. It defines the business mapping independently of database layout.

| Binding | Manufacturer | Fleet operator |
| --- | --- | --- |
| `Inspectable` | ProductionBatch | Vehicle |
| Stable source key | Plant ID and batch number | Fleet ID and vehicle ID |
| Display name | Lot label | Fleet number |
| Site at completion | Plant recorded on the inspection | Depot assignment effective at completion |
| Failed result | Nonconformance | MaintenanceFinding |
| Optional follow-up | Request quality review | Request a work order for qualifying brake failures |

Assign a stable object reference within the customer environment. Map source system, type and source key to that reference. If two systems identify the same vehicle, record the approved correspondence. Reject ambiguous matches. Preserve the original result key and mapping revision so an operator can explain a finding or rebuild it without sending another work request.

### What the platform would prepare

Validate keys, units, required fields, reference coverage and relationship cardinality against source data before publishing a revision. Compile the bindings once. Keep one approved analytical catalog and make it available to both Analytics and Explorer through a read-only connection in the spoke. Their private application databases remain separate.

| Question | Data to read | Candidate query path |
| --- | --- | --- |
| What was inspected most recently on this vehicle? | One row per inspection | Filter by stable subject ID, order by completion time and inspection ID, limit the result. Use a matching composite index. |
| How many inspections failed by site? | One row per inspection with site at completion and failed check count | Count rows with a positive failure count and sum the check counts separately. Add a daily summary if justified by usage. |
| Which failed checks have open work? | One row per result, links from results to orders and current order state | Filter failed results using `EXISTS` over the links and open orders. Look up links by result ID. |
| Should a work order be created? | A committed finding and the active customer rule | Invoke an authorized action on Work Orders with a stable request ID. Keep mapping refreshes free of side effects. |

Use typed columns for keys, dates, common filters and measures. A sparse property used only on a detail page can remain in JSONB. Promote it to a typed column or add a targeted [expression index](https://www.postgresql.org/docs/18/indexes-expressional.html) when a measured query justifies it. Avoid reconstructing each business row from one generic row per property on every dashboard read.

## Local PostgreSQL experiment

A small SQL fixture used two different source shapes and the same local ID `42` for a batch and a vehicle. The batch supplied a plant directly. The fleet record required a join to the depot assignment valid on the inspection date. Both mappings supplied the same columns to a single aggregation. The SQL returned the following results.

| Site at completion | Failed inspections | Failed checks | Checks with open work |
| --- | ---: | ---: | ---: |
| Mill | 1 | 1 | 0 |
| North Depot | 1 | 2 | 1 |

The example counted results with an open order using an existence test and grouped them by inspection before counting inspections. The vehicle's later move generated no South Depot row. This tests the SQL semantics with synthetic sources. Automated mapping generation and the two application integrations remain to be built.

Joining two failed results and three open orders on inspection ID produced **six rows**. Distinct IDs recovered the three correct totals, but that join alone cannot establish which check led to an order. That requires the result-to-order relationship.

The timing test compared four ways to serve a 30-day report. All returned identical per-site counts of failed inspections and failed checks. The experiment started with the number of failed checks already computed per inspection. It isolates the cost of reading those counts.

| Storage | One site, median ms | All 50 sites, median ms | Rows entering the all-site aggregation |
| --- | ---: | ---: | ---: |
| Typed columns | 0.036 | 2.342 | 30,000 |
| Typed site and day, failed count in JSONB | 0.076 | 4.231 | 30,000 |
| JSONB with site and day expression indexes | 0.081 | 6.023 | 30,000 |
| Materialized daily totals by site | 0.007 | 0.174 | 1,500 |

The daily summary reduced the aggregation input from 30,000 rows to 1,500. Reading JSONB remained inexpensive for one site, and extracting a measure repeatedly became more visible across sites. Start with typed detail rows. Add a summary once real workload measurements justify refresh and correction costs. The timing here excludes storing and maintaining that extra copy. A [PostgreSQL materialized view](https://www.postgresql.org/docs/18/rules-materializedviews.html) needs an explicit freshness policy.

**Scope.** Local PostgreSQL 18.7 on Linux arm64, 256 MB shared buffers, 360,000 synthetic inspections over 360 days, 50 sites and 20 inspections per site per day. Each layout had a B-tree on site and day, using expressions for the document layout. Twelve timed runs per query followed a warmup, rotating query order. All used bitmap heap scans with zero shared blocks read from outside the buffer cache. Measurements exclude planning, ingestion, refresh, networking, concurrent traffic and product rendering. They provide no vendor performance comparison.

## First proof in our products

The sibling checkouts under `platform/products/{analytics,explorer}/apps/api/src/` already describe grain, keys, field roles, units and many-to-one lookups in `models/semantic/registry.py`. Both `models/semantic/views.py` registries are empty Python tuples. The catalog services combine those declarations with PostgreSQL metadata. Analytics already checks for joins that repeat rows in `services/analytics/datafield/source.py`. Explorer separately grants access to its own uploaded data.

The original proposal used a dedicated read-only connection from each product to an ontology database. The [HTTP decision](../architecture/ontology.md#http-between-products-and-ontology) supersedes that proposal. For the first proof, have both backends query the same published run through Ontology. The SQL layouts above remain [serving options inside Ontology](ontology-communication.md#where-to-store-results). Keep each product’s database for its own transactions and isolate Explorer uploads.

1. Load synthetic manufacturer and fleet sources into separate test environments. Use the same product images and contract version with different mapping configurations.
2. Check that both products agree on the counts above. Move the vehicle to another depot and confirm its historical site stays fixed. Change an order's current status and check the open-work list.
3. Reject a source with duplicate identities or ambiguous site history before switching revisions. Keep the last valid revision available.
4. Add a customer-only property and a second inspectable type. Require no product rebuild, platform migration written by an FDE or upstream merge. Measure the actual query plans, refresh cost and freshness before adding indexes or summaries.

## Reproducing the SQL checks

Run these blocks separately in a disposable, empty PostgreSQL 18.7 database. The timing test used 256 MB of shared buffers. Its short view names stand for typed rows (`t`), hybrid rows (`h`) and JSONB documents (`j`). The summary is `daily`.

<details>
<summary>Two customer mappings and one aggregation</summary>

```sql
WITH
-- Two sources use "42" for different subjects and different site conventions.
batches(plant, lot, completed_on) AS (
  VALUES ('Mill', '42', DATE '2026-11-12')
),
vehicles(fleet, unit, inspected_on) AS (
  VALUES ('West', '42', DATE '2026-11-12')
),
assignments(fleet, unit, depot, valid_from, valid_until) AS (
  VALUES ('West','42','North', DATE '2026-01-01', DATE '2026-12-01'),
         ('West','42','South', DATE '2026-12-01', DATE '2027-01-01')
),
-- Only this mapping depends on the source shapes. Keys are illustrative.
inspections(id, subject_ref, site_at_completion, completed_on) AS (
  SELECT 1, ARRAY['batch', plant, lot], plant, completed_on FROM batches
  UNION ALL
  SELECT 2, ARRAY['vehicle', v.fleet, v.unit], a.depot, v.inspected_on
  FROM vehicles v JOIN assignments a USING (fleet, unit)
  WHERE v.inspected_on >= a.valid_from AND v.inspected_on < a.valid_until
),
results(id, inspection_id, passed) AS (
  VALUES (11,1,true), (12,1,false), (21,2,false), (22,2,false)
),
orders(id, result_id, status) AS (
  VALUES (91,21,'open'), (92,21,'open'), (93,21,'open')
),
per_inspection AS (
  SELECT inspection_id, count(*) AS failures,
         count(*) FILTER (WHERE EXISTS (
           SELECT FROM orders o WHERE o.result_id=r.id AND o.status='open'
         )) AS failures_with_open_work
  FROM results r WHERE passed IS FALSE GROUP BY inspection_id
)
SELECT i.site_at_completion, count(f.inspection_id) AS failed_inspections,
       coalesce(sum(f.failures),0) AS failed_checks,
       coalesce(sum(f.failures_with_open_work),0) AS checks_with_open_work
FROM inspections i LEFT JOIN per_inspection f ON f.inspection_id=i.id
GROUP BY i.site_at_completion ORDER BY i.site_at_completion;
```

</details>

<details>
<summary>Storage layouts, timing loop and unsafe join example</summary>

```sql
SET max_parallel_workers_per_gather = 0;
SET jit = off;

CREATE TABLE typed AS
SELECT d*1000+s*20+r AS id, s AS site, d AS day_no,
       CASE WHEN (d+s+r)%5=0 THEN 1+(d+s+7*r)%3 ELSE 0 END AS failed
FROM generate_series(0,359) d, generate_series(0,49) s, generate_series(0,19) r
ORDER BY id;

CREATE TABLE hybrid AS
SELECT id, site, day_no, jsonb_build_object('failed', failed) AS extra
FROM typed ORDER BY id;

CREATE TABLE docs AS
SELECT id, jsonb_build_object('site',site,'day_no',day_no,'failed',failed) AS data
FROM typed ORDER BY id;

CREATE MATERIALIZED VIEW daily AS
SELECT site, day_no, count(*) FILTER (WHERE failed > 0) AS inspections,
       sum(failed) AS checks
FROM typed GROUP BY site,day_no ORDER BY day_no,site;

CREATE INDEX ON typed (site,day_no);
CREATE INDEX ON hybrid (site,day_no);
CREATE INDEX ON docs (((data->>'site')::int), ((data->>'day_no')::int));
CREATE INDEX ON daily (site,day_no);

CREATE VIEW t AS SELECT site, day_no, (failed>0)::int AS inspections, failed AS checks FROM typed;
CREATE VIEW h AS SELECT site, day_no, ((extra->>'failed')::int>0)::int AS inspections, (extra->>'failed')::int AS checks FROM hybrid;
CREATE VIEW j AS SELECT (data->>'site')::int AS site, (data->>'day_no')::int AS day_no,
  ((data->>'failed')::int>0)::int AS inspections, (data->>'failed')::int AS checks FROM docs;
VACUUM ANALYZE;

SELECT version();
SELECT relname,pg_total_relation_size(oid) FROM pg_class WHERE relname IN ('typed','hybrid','docs','daily');
CREATE TEMP TABLE results (workload text, model text, run int, ms float, rows_read int, scan text, reads int);
DO $$
DECLARE
  models text[] := ARRAY['t','h','j','daily'];
  q text; pred text; m text; report json; base jsonb; actual jsonb;
BEGIN
  FOREACH pred IN ARRAY ARRAY['',' AND site=17'] LOOP
    base := NULL;
    FOR i IN 0..12 LOOP
      FOR k IN 0..3 LOOP
        m := models[1+(i+k)%4];
        q := format('SELECT site,sum(inspections) AS inspections,sum(checks) AS checks FROM %I WHERE day_no >= 330 AND day_no < 360 %s GROUP BY site',m,pred);
        IF i=0 THEN
          EXECUTE 'SELECT jsonb_agg(a ORDER BY site) FROM ('||q||') a' INTO actual;
          IF base IS NULL THEN base := actual; END IF;
          IF actual IS DISTINCT FROM base THEN RAISE EXCEPTION 'mismatch %',m; END IF;
          RAISE NOTICE '% matched, groups %, example %',m,jsonb_array_length(actual),actual->0;
        END IF;
        EXECUTE 'EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) ' || q INTO report;
        IF i>0 THEN
          INSERT INTO results VALUES (CASE WHEN pred='' THEN 'all' ELSE 'one' END, m,i,
             (report->0->>'Execution Time')::float,(report->0->'Plan'->'Plans'->0->>'Actual Rows')::numeric::int,
             report->0->'Plan'->'Plans'->0->>'Node Type',(report->0->'Plan'->>'Shared Read Blocks')::numeric::int);
        END IF;
      END LOOP;
    END LOOP;
  END LOOP;
END $$;
SELECT workload,model,scan,rows_read AS input_to_aggregate, max(reads) AS max_shared_reads, count(*) AS runs,
 round(percentile_cont(0.5) WITHIN GROUP(ORDER BY ms)::numeric,3) AS median_ms,
 round(min(ms)::numeric,3) AS min_ms, round(max(ms)::numeric,3) AS max_ms FROM results GROUP BY workload,model,scan,rows_read ORDER BY 1,2;

WITH checks(inspection_id, result_id) AS (VALUES(42,1),(42,2)),
     orders(inspection_id, order_id) AS (VALUES(42,4),(42,5),(42,6))
SELECT count(*) AS naive_rows, count(distinct inspection_id) AS failed_inspections, count(distinct result_id) AS failed_checks, count(distinct order_id) AS open_orders
FROM checks JOIN orders USING(inspection_id);
```

</details>
