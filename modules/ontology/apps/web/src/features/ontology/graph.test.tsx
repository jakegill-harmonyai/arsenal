import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { PipelineDefinition, PipelineSpec, PythonPlan, StepRead } from "@/api/generated";
import { selectable, type Definition } from "./catalog";
import { chains, explain, findNode, origin, pipelineGraph, related } from "./graph";
import { MappingGraph, size } from "./MappingGraph";
import type { coverage } from "./mapping";
import { PipelinePreview } from "./PipelinePreview";

const input: PipelineSpec["inputs"][string] = { fields: { id: "string", passed: "boolean" }, key: ["id"] };
const spec: PipelineSpec = {
  name: "failures",
  inputs: {
    sites: { fields: { id: "string" }, key: ["id"] },
    inspections: { ...input, references: { sites: ["site"] } },
    orders: input,
  },
  steps: [
    { id: "open_orders", operation: "filter", input: "orders", field: "status", comparison: "ne", value: "closed" },
    { id: "orders_seen", operation: "project", input: "open_orders", fields: ["id"], distinct: true },
    { id: "failed", operation: "filter", input: "inspections", field: "passed", comparison: "eq", value: false },
    {
      id: "with_orders",
      operation: "join",
      input: "failed",
      right: "orders_seen",
      match: { id: "id" },
      columns: { order: "id" },
      kind: "left",
    },
    {
      id: "totals",
      operation: "group",
      input: "with_orders",
      by: ["site"],
      count: "failures",
      aggregates: { ordered: { op: "count", field: "order", requires: ["orders"] } },
    },
  ],
  output: { step: "totals", key: ["site"] },
};
const names = ["sites", "inspections", "orders"];
const inputs = names.map((name) => ({ name, skipped: false, total: 1, count: 1 }));
const lookup = { table: "raw.cells", match: { id: "id" }, columns: { site: "site" } };
const sources = {
  sites: { table: "raw.cells" },
  inspections: { table: "raw.inspections", lookups: [lookup] },
  orders: { table: "raw.orders", lookups: [{ ...lookup, effective: { at: "at", start: "from", end: "to" } }] },
};
const pairs = (graph: ReturnType<typeof pipelineGraph>) => graph.edges.map((edge) => [edge.source, edge.target, edge.targetHandle]);

test("every typed step and the tables behind it appear once, in reading order", () => {
  const graph = pipelineGraph(inputs, sources, { spec });
  expect(graph.nodes.filter((node) => node.id === "raw:raw.cells")).toHaveLength(1);
  expect(pairs(graph)).toEqual(
    expect.arrayContaining([
      ["raw:raw.cells", "map:sites", "direct"],
      ["raw:raw.cells", "map:inspections", "lookup-0"],
      ["map:orders", "step:orders_seen", "input"],
      ["step:failed", "step:with_orders", "input"],
      ["step:orders_seen", "step:with_orders", "right"],
      ["step:with_orders", "step:totals", "input"],
      ["step:totals", "definition", "result"],
    ]),
  );
  const x = new Map(graph.nodes.map((node) => [node.id, node.position.x]));
  for (const { source, target } of graph.edges) expect(x.get(source)).toBeLessThan(x.get(target)!);
  const ports = graph.nodes.find((node) => node.id === "map:orders")!.data.ports.map((port) => port.label);
  expect(ports).toEqual(["Source", "Time lookup"]);
});

test("an input that only checks references keeps a dashed line to the input it checks", () => {
  const { edges } = pipelineGraph(inputs, sources, { spec });
  const reference = edges.find((edge) => edge.source === "map:sites")!;
  expect([reference.target, reference.targetHandle]).toEqual(["map:inspections", "reference-sites"]);
  expect(reference.style?.strokeDasharray).toBeTruthy();
});

test("row-by-row steps share a card unless another step also reads the rows between them", () => {
  expect(chains(spec).map((steps) => steps.map((step) => step.id))).toEqual([
    ["open_orders", "orders_seen"],
    ["failed"],
    ["with_orders"],
    ["totals"],
  ]);
  const shared = structuredClone(spec);
  shared.steps[3] = { ...shared.steps[3], right: "open_orders" } as (typeof spec.steps)[number];
  expect(chains(shared)[0].map((step) => step.id)).toEqual(["open_orders"]);
});

test("installed SQL is one node with a port for each input", () => {
  const graph = pipelineGraph(inputs, sources);
  const y = new Map(graph.nodes.map((node) => [node.id, node.position.y]));
  const ports = graph.nodes.find((node) => node.id === "query")!.data.ports.map((port) => port.label);
  expect(ports).toEqual(names.toSorted((a, b) => y.get("map:" + a)! - y.get("map:" + b)!));
  expect(graph.nodes.some((node) => node.data.kind === "step")).toBe(false);
  expect(pairs(graph)).toContainEqual(["query", "definition", "result"]);
});

test("each Python transform is a card with a port for every input it reads", () => {
  const plan: PythonPlan = {
    image: "sha256:" + "0".repeat(64),
    project: "app:project",
    steps: [
      { id: "open_orders", operation: "python", inputs: ["orders"], fields: { id: "String" }, description: "Orders still open" },
      { id: "late", operation: "python", inputs: ["open_orders", "sites"], fields: { id: "String" } },
    ],
    output: "late",
  };
  const graph = pipelineGraph(inputs, sources, { plan });
  expect(pairs(graph)).toEqual(
    expect.arrayContaining([
      ["map:orders", "step:open_orders", "orders"],
      ["step:open_orders", "step:late", "open_orders"],
      ["map:sites", "step:late", "sites"],
      ["step:late", "definition", "result"],
    ]),
  );
  expect(findNode(graph.nodes, "step:open_orders")!.data.lines).toEqual(["Orders still open"]);
  expect(findNode(graph.nodes, "step:late")!.data.lines).toEqual(["Python transform"]);
});

test("a missing source keeps its input visible with an unfinished line", () => {
  const graph = pipelineGraph([{ ...inputs[2], count: 0 }], {});
  const edge = graph.edges.find((item) => item.source === "empty:orders")!;
  expect([edge.target, edge.style?.strokeDasharray]).toEqual(["map:orders", "5 5"]);
});

test("links to upstream resources and to steps inside a card still open", () => {
  const { nodes, edges } = pipelineGraph(inputs, sources, { spec });
  expect(findNode(nodes, "origin:raw.cells")?.id).toBe("raw:raw.cells");
  expect(findNode(nodes, "raw:raw.cells")?.id).toBe("raw:raw.cells");
  expect(findNode(nodes, "step:open_orders")?.id).toBe("step:orders_seen");
  expect(findNode(nodes, "")).toBeUndefined();
  const path = related(edges, "step:orders_seen");
  expect(path.has("map:orders") && path.has("definition")).toBe(true);
  expect(path.has("step:failed") || path.has("map:inspections")).toBe(false);
});

test("steps and row counts read as plain statements", () => {
  expect(spec.steps.map(explain)).toEqual([
    "status ≠ closed",
    "Distinct id",
    "passed is false",
    "Match on id",
    "Group by site",
  ]);
  expect(origin(spec.steps[3], "order")).toBe("← orders_seen.id");
  expect(origin(spec.steps[4], "failures")).toBe("Number of rows");
  expect(origin(spec.steps[4], "ordered")).toBe("Rows with order, empty without orders");
  expect(size(3, 121, 1440)).toBe("3 columns · 121 of 1,440 rows");
  expect(size(1, 1440, 1440)).toBe("1 column · 1,440 rows");
  expect(size(3)).toBe("3 columns");
});

test("the picker offers an older version only while it is published, newest or already open", () => {
  const item = (id: string, published: boolean) =>
    ({ name: id, pipeline: { id }, publication: published ? {} : undefined }) as Definition;
  const [old, current, draft, other] = [item("a@1", false), item("a@2", true), item("a@3", false), item("b@1", false)];
  const items = [old, current, draft, other];
  expect(selectable(items, current)).toEqual([current, draft, other]);
  expect(selectable(items, old)).toEqual(items);
});

test("the preview lists searchable columns and lets each step in a card be opened", () => {
  const { nodes } = pipelineGraph(inputs, sources, { spec });
  const selection = findNode(nodes, "step:orders_seen")!.data;
  const read = (fields: Record<string, string>) => ({ fields, nullable: [], key: ["id"], lineage: {} }) as unknown as StepRead;
  const steps = { open_orders: read({ id: "string", status: "string" }), orders_seen: read({ id: "string" }) };
  const pipeline = { inputs: {}, output: { fields: { site: "string" }, key: ["site"] }, measures: {} } as unknown as PipelineDefinition;
  const select = vi.fn();
  const props = { pipeline, sources, steps, select, name: "Orders seen" };
  const { rerender } = render(<PipelinePreview {...props} selection={selection} step="open_orders">Rows</PipelinePreview>);
  const columns = () => within(screen.getByRole("list", { name: "Columns" })).getAllByRole("listitem");
  expect(columns()).toHaveLength(2);
  fireEvent.change(screen.getByRole("searchbox", { name: "Search 2 columns" }), { target: { value: "stat" } });
  expect(columns()).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: /Distinct id/ }));
  expect(select).toHaveBeenCalledWith("step:orders_seen");

  rerender(<PipelinePreview {...props} step="">{null}</PipelinePreview>);
  fireEvent.click(screen.getByRole("button", { name: "Expand data preview" }));
  expect(select).toHaveBeenLastCalledWith("definition");
});

test("source details open from a dataset that a sync maintains", () => {
  const sync = { name: "s", connection: "quality_exports", resource: "inspection_results", destination: "raw.cells" };
  const select = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
  render(
    <QueryClientProvider client={client}>
      <PipelinePreview
        {...{ sources, select, steps: {}, step: "", name: "Cells" }}
        pipeline={{} as PipelineDefinition}
        sync={sync as never}
        selection={{ kind: "source", table: "raw.cells", tone: "source", ports: [], lines: [] }}
      >
        Rows
      </PipelinePreview>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Inspect source Quality exports · Inspection results" }));
  expect(select).toHaveBeenCalledWith("origin:raw.cells");
});

test("the canvas renders every kind of card and reports the clicked one", () => {
  const read = (fields: string[]) => ({ fields: Object.fromEntries(fields.map((name) => [name, "string"])) }) as StepRead;
  const fields = { site: "string" };
  const pipeline = { inputs: spec.inputs, output: { fields, key: ["site"] }, measures: {} } as unknown as PipelineDefinition;
  const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
  const select = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <MappingGraph
        {...{ pipeline, sources, select }}
        outputName="Failures"
        refreshLabel="Current"
        kind="Dataset"
        stats={{ inputs, missing: [], omitted: [] } as unknown as ReturnType<typeof coverage>}
        origins={new Map()}
        active="step:failed"
        topology={pipelineGraph(inputs, sources, { spec })}
        steps={{ failed: read(["id", "passed"]) }}
        rows={{ inspections: 1440, failed: 121 }}
      />
    </QueryClientProvider>,
  );
  // Cards stay hidden until the browser measures them, which this environment cannot do.
  const card = (name: string) => screen.getByLabelText(name);
  expect(card("Inspect step Failed").getAttribute("aria-pressed")).toBe("true");
  expect(within(card("Inspect step Failed")).getByText("2 columns · 121 of 1,440 rows")).toBeTruthy();
  expect(within(card("Inspect transformation orders")).getByText("Time lookup")).toBeTruthy();
  expect(within(card("Inspect output Failures")).getByText("Current")).toBeTruthy();
  fireEvent.click(card("Inspect raw.cells"));
  expect(select).toHaveBeenCalledWith("raw:raw.cells");
});
