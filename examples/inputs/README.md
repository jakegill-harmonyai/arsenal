# Inspection failures through a named input

The [requirements file](inspection-failures.json) travels with the [dashboard](dashboard.mjs). It specifies the expected dataset without naming a local pipeline. The original factory dashboards and resource selections stay independent.

1. Open **[Registrar](http://127.0.0.1:5391/registrar) → Analytics → Contract → Resources**. Provide `failures_by_site@1` if needed.
2. In **Inputs**, choose **Import requirements** and select `examples/inputs/inspection-failures.json`. If the application already declares other capabilities, merge this capability into the existing document to keep them. Choose **Apply to draft**.
3. Open **Map input**. Select `failures_by_site@1`. Map each expected field to its same-named column in the factory dataset. Check the definition and sample under **Preview mapping**. Review and save the Contract.
4. Run `node examples/install-dashboards.mjs --mapped` from the repository root. The installer verifies all five visuals and creates a separate dashboard only if its title is absent. Open the URL it prints.

| Expected field | Factory column | Meaning |
| --- | --- | --- |
| `site` | `site` | One row per site |
| `failed_inspections` | `failed_inspections` | Count each inspection at most once |
| `failed_checks` | `failed_checks` | Count all failed checks |
| `checks_with_open_work` | `checks_with_open_work` | Count checks with open work. Null means the work order source is unavailable. |

Analytics reads `quality.inspection_summary@1`. A different factory could map `site` to a local `plant` key while keeping the same dashboard. Mapping `failed_inspections` to `failed_checks` fails the grain and unit checks. Use Pipelines to publish a missing measure.

## Object and link example

Use [inspection-tools.json](inspection-tools.json) on a separate registration. Provide `ProductionLot`, `Gauge` and `InspectedWith`. Map the required `subject` to `ProductionLot` with `ref` and `label`. The capability is now ready even if the other two inputs stay unassigned.

To enable traversal, bind the optional `tool` to `Gauge` with `ref` as its reference and `instrument` as its label. Bind `tools` to `InspectedWith`. Preview from `LOT-8000` and check the relationship direction. After save, a client can call `GET /applications/{application_id}/ontology/inputs/inspect.tools@2/links/LOT-8000` and receive projected tools.

The [browser test](../../tests/integration/verify-inputs.mjs) runs in the isolated product suite. It also unbinds the input and verifies that the visual can no longer read it.
