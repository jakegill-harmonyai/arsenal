# Object links

When a gauge fails calibration, an engineer needs a list of production lots measured with that instrument. The ERP tracks individual readings. Ontology publishes the relationship once so every application can follow it.

## The factory example

In the shell, open [Production Lot → Relationships](http://127.0.0.1:5391/ontology?pipeline=subjects%401&resource=ProductionLot&tab=relationships). Choose **Inspected With** on the edge, then **View lineage**. Select the output node to preview the pairs.

| Link type | Stored evidence | Forward role | Reverse role |
| --- | --- | --- | --- |
| Inspection.subject | Each inspection stores a lot reference | Inspection → `subject` → one ProductionLot | ProductionLot → `inspections` → many Inspections |
| InspectedWith | Each distinct lot and gauge pair has one row | ProductionLot → `inspected_with` → many Gauges | Gauge → `production_lots` → many ProductionLots |

The [binding](../apps/api/examples/erp/lot_gauges.yaml) translates ERP column names into the inputs of the [link pipeline](../apps/api/examples/lot_gauges.yaml). Each reading must reference an inspection. The transformation runs against those mapped inputs.

```sql
SELECT DISTINCT i.lot_id AS lot_ref, r.gauge_id AS gauge_ref
FROM inspections i JOIN readings r ON i.inspection_id = r.inspection_id
```

Setup and final inspections repeat measurements. The 1,440 readings yield **720 distinct links** across 240 lots and 12 gauges. Each lot has three gauges. Each gauge has 60 lots. The relation records use at any time in the published inputs. To scope a recall to a time interval, use the timestamped readings. Counting links gives the number of distinct pairs.

## Declare a link

The [installation registry](../apps/api/examples/registry.yaml) binds names to installed pipelines. Both endpoint types must expose a required string `ref` key and a label. The [gauge pipeline](../apps/api/examples/gauges.yaml) derives these from the readings. The lot pipeline already exists.

```yaml
links:
  InspectedWith:
    pipeline: lot_gauges@1
    source: ProductionLot
    target: Gauge
    source_field: lot_ref
    target_field: gauge_ref
    forward: inspected_with
    reverse: production_lots
```

Each dedicated link pipeline has exactly two required string columns. Together they form the composite key. Each column maps to the corresponding object's `ref`. The registry rejects unknown endpoints, duplicate roles on the same object type and conflicting pipeline assignments. A link can connect types supplied by different pipelines.

For a foreign key, keep the reference field on the [object's pipeline definition](../apps/api/examples/observations.yaml). Bind its role through `targets` and optionally give the reverse role a name through `inverses`. For example, `Inspection` uses `targets: {subject: ProductionLot}` and `inverses: {subject: inspections}`. The default inverse is `inverse_<lowercase source type>_<role>`. The source key itself gives a one-to-one link. Other single references give many-to-one links. Both appear in **Ontology → Link types**. Only a link with its own pipeline has a separate entry in **Pipelines**.

For repeated events with their own identity or properties, such as a measurement with a timestamp and value, model the event as an object with two references. This version supports direct references and pairs. It does not synthesize additional links through intermediary objects.

## Publish and read

1. Install the registry and pipeline definitions on the API and worker. Publish both endpoint pipelines before submitting the link run. The [factory seed](../apps/api/examples/erp/seed.py) does this in order and skips existing publications. An older narrow demo needs the [column upgrade](../apps/web/README.md#local-factory-demo) before seeding.
2. Submission pins both endpoint snapshots along with the raw inputs. The worker checks the pair key and rejects references absent from either pinned endpoint. A failed refresh leaves the previous successful publication available. Replays use the original pins. The standalone CLI runs the table transformation without the installation's endpoint checks.
3. Discover roles through `GET /ontology/link-types`. Follow a role through `GET /ontology/objects/{type}/{ref}/links/{role}`. The same route serves both directions and both backing strategies. The older singular `/relationships/{role}` route still resolves a forward foreign key.

Try these reads in the local workspace.

```sh
base=http://127.0.0.1:5391/products/ontology/api/ontology
curl -fsS "$base/link-types"
curl -fsS "$base/objects/ProductionLot/LOT-8000/links/inspected_with"
curl -fsS "$base/objects/Gauge/G-MCH-C01-1/links/production_lots?limit=100"
curl -fsS "$base/objects/ProductionLot/LOT-8000/links/inspections"
```

Pages are ordered by target reference. The default limit is 50 and the maximum is 500. Pass `next_cursor` as `cursor` until `has_more` is false. An existing object with no matches returns an empty page. Unknown roles and source objects return 404.

Each page reads the latest successful refresh of each participating pipeline in one ledger query. The service filters the edge data and fetches all targets for the page together. Refreshes are independent. A cursor from a different request or changed publication returns 400. Restart the traversal. Missing publications, mismatched pipeline definitions or dangling targets on the selected page return 409. Restore the endpoints or refresh the link pipeline. Refresh links after changing the source mappings or endpoint membership.
