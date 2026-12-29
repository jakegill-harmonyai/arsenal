import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import type { DatasetRead, GetObjectTypesResponse, PipelineDefinition } from "@/api/generated";
import {
  getDatasetsOptions,
  getLinkTypesOptions,
  getObjectTypesOptions,
  getPipelinesOptions,
  getRunRowsOptions,
} from "@/api/generated/@tanstack/react-query.gen";
import { App } from "./App";
import { DatasetSchema } from "./DatasetSchema";

const report: PipelineDefinition = {
  id: "cost_per_site@1",
  interface: "Report@1",
  inputs: {},
  output: { fields: { site: "string", cost: "int" }, key: ["site"], nullable: ["cost"] },
  measures: { cost: { description: "Total cost", unit: "USD", grain: "sites" } },
  relationships: {},
  engines: ["duckdb"],
};

const publication: DatasetRead = {
  pipeline: report.id,
  run_id: 12,
  binding_id: 8,
  snapshot_id: "42",
  finished_at: "2026-01-01T00:00:00Z",
  interface: null,
  output: { ...report.output, fields: { ...report.output.fields, shift: "string" } },
  relationships: {},
  measures: { cost: { description: "Shift expenses", unit: "USD", grain: "shifts" } },
};

function openOntology(
  query = "",
  publications: DatasetRead[] = [],
  types: GetObjectTypesResponse = { Lot: { pipeline: "lots@1" } },
) {
  window.history.replaceState(null, "", "/" + query);
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(getPipelinesOptions().queryKey, [
    report,
    { ...report, id: "draft@1" },
    { ...report, id: "pairs@1" },
    {
      ...report,
      id: "lots@1",
      interface: "Inspectable@1",
      output: { fields: { ref: "string", label: "string" }, key: ["ref"] },
      measures: {},
    },
  ]);
  client.setQueryData(getObjectTypesOptions().queryKey, types);
  client.setQueryData(getLinkTypesOptions().queryKey, [
    {
      name: "RelatedLots",
      source: "Lot",
      target: "Lot",
      source_field: "source",
      target_field: "target",
      forward: "related",
      reverse: "related_by",
      cardinality: "many_to_many",
      backing: "join_table",
      pipeline: "pairs@1",
    },
  ]);
  client.setQueryData(getDatasetsOptions().queryKey, publications);
  client.setQueryData(getRunRowsOptions({ path: { run_id: 12 }, query: { limit: 500 } }).queryKey, {
    run_id: 12,
    rows: [{ site: "West", shift: "Night", cost: 120 }],
    truncated: true,
  });
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
}

test("only registered objects supply ontology properties and interfaces", () => {
  openOntology();
  const nav = within(screen.getByRole("navigation", { name: "Ontology resources" }));
  expect(nav.queryByText("Measures")).toBeNull();
  expect(nav.getByRole("button", { name: "Datasets 0" })).toBeTruthy();
  expect(screen.queryByText("Cost per site")).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "cost" } });
  expect(screen.getByText("No matching resources.")).toBeTruthy();
  fireEvent.click(nav.getByRole("button", { name: "Interfaces 1" }));
  expect(screen.getByText("Inspectable@1")).toBeTruthy();
  expect(screen.queryByText("Report@1")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Properties 2" }));
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.getByRole("columnheader", { name: "Object type" })).toBeTruthy();
  expect(screen.queryByText("cost")).toBeNull();
  expect(screen.queryByText("Measure")).toBeNull();
});

test("an object type is listed and found under every interface it implements", () => {
  openOntology("?section=Interfaces", [], {
    Lot: { pipeline: "lots@1", interfaces: ["Inspectable@1", "Shippable@1"] },
  });
  for (const name of ["Inspectable@1", "Shippable@1"]) {
    const group = screen.getByRole("heading", { name }).closest("section")!;
    expect(within(group).getByRole("button", { name: "Lot" })).toBeTruthy();
  }
  const nav = within(screen.getByRole("navigation", { name: "Ontology resources" }));
  expect(nav.getByRole("button", { name: "Interfaces 2" })).toBeTruthy();
  fireEvent.click(nav.getByRole("button", { name: "Object types 1" }));
  expect(screen.getByText("Inspectable@1 · Shippable@1")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "shippable" } });
  expect(screen.getByRole("button", { name: "Open Lot" })).toBeTruthy();
});

test("old dataset bookmarks provide a path to Pipelines without exposing a definition", () => {
  openOntology("?section=Datasets&pipeline=cost_per_site@1&resource=cost_per_site@1");
  expect(screen.getByRole("button", { name: "Open in Pipelines" })).toBeTruthy();
  expect(screen.queryByText("View lineage")).toBeNull();
  expect(screen.queryByRole("table")).toBeNull();
});

test("dataset schemas show column constraints and only their own measure metadata", () => {
  const { rerender } = render(<DatasetSchema pipeline={report} close={() => {}} />);
  const table = within(screen.getByRole("table"));
  expect(table.getByRole("columnheader", { name: "Column" })).toBeTruthy();
  expect(table.getByRole("row", { name: /site.*Primary key/ })).toBeTruthy();
  expect(table.getByRole("row", { name: /cost.*Nullable.*Total cost.*USD.*sites/ })).toBeTruthy();
  rerender(<DatasetSchema pipeline={{ ...report, measures: {} }} close={() => {}} />);
  expect(table.queryByText("Measure")).toBeNull();
  expect(table.queryByText("Total cost")).toBeNull();
});

test("the browser lists only published standalone datasets and preserves search across previews", async () => {
  openOntology("?section=Datasets", [
    publication,
    { ...publication, run_id: 13, pipeline: "pairs@1" },
    { ...publication, run_id: 14, pipeline: "lots@1" },
  ]);
  expect(screen.getByRole("button", { name: "Datasets 1" })).toBeTruthy();
  const list = within(await screen.findByRole("table", { name: "Published datasets" }));
  expect(list.getAllByRole("row")).toHaveLength(2);
  const search = screen.getByRole("searchbox", { name: /Search resources/ });
  fireEvent.change(search, { target: { value: "unmatched" } });
  expect(screen.getByText("No matching datasets.")).toBeTruthy();
  fireEvent.change(search, { target: { value: "shift expenses" } });
  fireEvent.click(screen.getByRole("button", { name: "Cost per site" }));
  const grid = within(await screen.findByRole("table", { name: "Cost per site" }));
  expect(grid.getByText("Night")).toBeTruthy();
  expect(screen.getByText("First 1 row – 3 columns")).toBeTruthy();
  expect(new URL(location.href).searchParams.get("dataset")).toBe(report.id);
  fireEvent.click(screen.getByRole("button", { name: "View schema" }));
  expect(screen.getByText("Shift expenses")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  fireEvent.click(screen.getByRole("button", { name: "Datasets" }));
  expect(screen.getByDisplayValue("shift expenses")).toBeTruthy();
});

test("a deep link cannot open an object backing table as a dataset", async () => {
  openOntology("pipelines?view=datasets&dataset=lots%401", [{ ...publication, pipeline: "lots@1" }]);
  expect(await screen.findByText("This dataset is unavailable.")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Datasets" }));
  expect(screen.getByText("No datasets have been published.")).toBeTruthy();
});

test("a dataset row opens its lineage without opening the preview", async () => {
  openOntology("?section=Datasets", [publication]);
  const list = within(await screen.findByRole("table", { name: "Published datasets" }));
  fireEvent.click(list.getByRole("button", { name: "View lineage" }));
  expect(location.pathname).toBe("/pipelines");
  expect(new URL(location.href).searchParams.get("pipeline")).toBe(report.id);
  expect(new URL(location.href).searchParams.get("dataset")).toBeNull();
});

test("links saved when Datasets was a Pipelines view still open the dataset", async () => {
  openOntology("pipelines?view=datasets&dataset=cost_per_site%401&pipeline=lots%401", [publication]);
  expect(await screen.findByRole("table", { name: "Cost per site" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Datasets" }));
  expect(location.pathname + location.search).toBe("/?section=Datasets");
});
