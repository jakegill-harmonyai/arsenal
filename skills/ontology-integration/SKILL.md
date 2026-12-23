---
name: ontology-integration
description: Map a named input or investigate a missing application dataset, object or relationship.
---

Start from [named inputs](../../ontology/README.md#named-application-inputs) and the [working examples](../../examples/inputs/README.md). Identify the instance, capability, version and the exact input the task uses.

1. Check the application's scoped `/inputs` and `/publications` responses. An unbound optional input can leave a capability ready. A required input needs a compatible published resource.
2. Inspect the draft in Registrar. Verify key, field types, units, grain and link direction. Check [readiness](../../ontology/docs/readiness.md) before changing a pipeline. Preview against a known synthetic record.
3. Use application-scoped HTTP or the [Python client](../../ontology/sdk/README.md) in the backend. Keep requests for the same report pinned to one publication run. Keep the customer's physical column and pipeline names in its bindings.
4. For a platform interface change, update the schemas on both sides of HTTP. Regenerate clients and run `make test-compatibility` and `make test-integration`. The [product test](../../tests/integration/verify-inputs.mjs) also checks withdrawal of access to a mapped dataset.
