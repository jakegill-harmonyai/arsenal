# Value Types

A lot weight and a material cost can both use decimals. They have different meanings, units and valid ranges. A Value Type gives a property a reusable definition that the worker and application Contracts can check. Its description tells the FDE what the value means. Only the structured fields enforce behavior.

## Define a vocabulary

Read `GET /ontology/management/model`. Use its revision ID as `base_revision` in a [change set](../README.md#manage-the-ontology). For example, the following `edits` establish a local convention for net mass.

```json
{
  "quantity_kinds": {"mass": {"canonical_unit": "kg"}},
  "units": {
    "kg": {"quantity_kind": "mass"},
    "g": {"quantity_kind": "mass", "scale": "0.001"}
  },
  "value_types": {
    "Mass@1": {
      "description": "Net mass of the material excluding its packaging",
      "base_type": "decimal",
      "quantity_kind": "mass",
      "canonical_unit": "kg",
      "constraints": [{"kind": "range", "minimum": 0}]
    }
  }
}
```

Declare `"net_weight": {"value_type": "Mass@1", "nullable": false}` in the object's properties. Include the same reference on the interface when every implementation must provide that exact guarantee. Submit whole object and interface members when editing. Both declarations can accompany the vocabulary in the same change. Validate and activate the revision before finalizing a pipeline that uses these units.

The service resolves the base type. An explicit `type` must agree. Primitive-only properties remain supported. Requiredness belongs to the property, so the same Value Type works for required and optional measurements.

## Normalize the source

The FDE verifies the unit in the source documentation and declares it on the pipeline input. Iceberg's numeric type alone cannot establish whether a value is grams or kilograms. This draft for `POST /ontology/management/pipeline-drafts` converts 52 g to 0.052 kg.

```json
{
  "name": "lots",
  "inputs": {
    "erp": {
      "fields": {"number": "string", "label": "string", "weight": "int"},
      "key": ["number"],
      "units": {"weight": "g"}
    }
  },
  "steps": [
    {"id": "normalized", "operation": "convert_unit", "input": "erp", "field": "weight", "target": "kg"}
  ],
  "output": {"step": "normalized", "key": ["number"]}
}
```

Use the [population workflow](ontology-population.md) to bind the source and assign the output column `weight` to `net_weight`. The mapping requires the declared canonical unit and base type. A plain cast preserves the source unit. A missing unit or mismatched quantity fails review.

Each quantity kind has one canonical unit with scale 1 and offset 0. The conversion computes `value × scale + offset` and emits a decimal. Only conversion to the canonical unit is supported. A finalized pipeline pins the registry revision and coefficients for reconstruction and replay. Retiring a source unit blocks new drafts from using it. Existing versions retain their conversions. Unit codes are case sensitive.

## Constraint rules

The worker checks every non-null value in constrained output columns. All declared rules must hold. Include each kind at most once.

| Kind | Applies to | Example |
| --- | --- | --- |
| Inclusive range | Integer, decimal or instant | `{"kind":"range","minimum":"0.01","maximum":"99.99"}` |
| Allowed values | Any supported type | `{"kind":"enum","values":["released","held"]}` |
| Character count | String | `{"kind":"length","minimum":1,"maximum":32}` |
| Full RE2 match | String | `{"kind":"regex","pattern":"LOT-[0-9]+"}` |
| Hyphenated UUID syntax | String | `{"kind":"uuid"}` |

Use `string`, `int`, `decimal`, `boolean` or `instant` as the base type. Include an offset on instants. Send fractional decimals as plain decimal strings to avoid binary rounding. Decimal comparisons accept up to 38 digits and 38 fractional places. Filters must fit the stored precision and scale exactly. Explicit decimal casts and conversion inputs must fit `DECIMAL(18,6)`. Coefficients must fit `DECIMAL(15,9)` and scale must be positive. Direct projections preserve the Iceberg decimal type.

## Review and operate

- A candidate run uses the rules from its change version. Changing the Value Type on an already mapped property requires a fresh candidate even if the pipeline and binding stay the same.
- A refresh uses the ontology revision pinned at submission. A violation identifies the property, type, rule and example key in the run error. The previous publication stays available. Replay uses the original rules.
- `GET /ontology/contract-resources` exposes the type reference and unit on published object columns. An application can require `{"type":"decimal","value_type":"Mass@1","unit":"kg"}`. Existing applications can continue to request only a primitive. Dataset columns can carry units independently of object property types.
- PostgreSQL stores definitions, constraints, enum members and property references in revision-specific tables. Activated IDs are immutable. Introduce a new version for changed meaning, update dependents explicitly and review the application impact. Retire unused members by setting them to `null`. A retired ID can only return through revision restoration.
- Upgrade the API and workers together. Drain old workers before enabling typed properties. API startup creates the additional tables. No data backfill is required for existing primitive properties.

See the [end-to-end tests](../apps/api/tests/api/test_values.py) for a working CSV import, published application selection and failed replacements.
