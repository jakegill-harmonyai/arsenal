import { Graph, layout } from "@dagrejs/dagre";
import type { Edge, Node } from "@xyflow/react";
import type { PipelineSpec, PythonPlan, PythonStep } from "@/api/generated";
import type { coverage, Sources } from "./mapping";

type TypedStep = PipelineSpec["steps"][number];
export type Operation = TypedStep | PythonStep;
export type Tone = "source" | "transform" | "join" | "aggregate" | "sql" | "output" | "empty";
type Step =
  | { kind: "source"; table: string }
  | { kind: "empty"; input: string }
  | { kind: "mapping"; input: string }
  | { kind: "step"; steps: Operation[] }
  | { kind: "query" }
  | { kind: "definition" };
export type PortLabel = { id: string; label: string };
export type PipelineNode = Node<Step & { tone: Tone; ports: PortLabel[]; lines: string[] }, "step">;

export const CARD = { width: 208, header: 36, row: 24 };
const comparisons = { eq: "=", ne: "≠", gt: ">", gte: "≥", lt: "<", lte: "≤" };

/** State what one step does without repeating its name. */
export function explain(step: Operation): string {
  switch (step.operation) {
    case "python":
      return step.description ?? "Python transform";
    case "filter":
      return typeof step.value === "boolean"
        ? step.field + (step.comparison === "ne" ? " is not " : " is ") + step.value
        : [step.field, comparisons[step.comparison], step.value].join(" ");
    case "project": {
      const count = step.fields.length + (step.fields.length === 1 ? " column" : " columns");
      if (step.distinct) return "Distinct " + (step.fields.length === 1 ? step.fields[0] : "rows");
      return (Object.keys(step.source ?? {}).length ? "Rename to " : "Select ") + count;
    }
    case "convert":
    case "convert_unit":
      return "Convert " + step.field + " to " + step.target;
    case "join":
      return "Match on " + Object.keys(step.match).join(", ");
    case "group":
      return "Group by " + step.by.join(", ");
  }
}

/** Explain a column this step creates. Columns passed through unchanged need no note. */
export function origin(step: Operation, field: string): string | undefined {
  if (step.operation === "project") {
    const source = step.source?.[field];
    return source && "← " + source;
  }
  if (step.operation === "join") {
    const source = step.columns[field];
    return source && "← " + step.right + "." + source;
  }
  if (step.operation === "group") {
    if (field === step.count) return "Number of rows";
    const rule = step.aggregates?.[field];
    if (!rule) return;
    const value = rule.op === "sum" ? "Sum of " + rule.field : "Rows with " + rule.field;
    return rule.requires?.length ? value + ", empty without " + rule.requires.join(", ") : value;
  }
  if ((step.operation === "convert" || step.operation === "convert_unit") && field === step.field)
    return "Converted to " + step.target;
}

const single = (step: TypedStep) => step.operation !== "join" && step.operation !== "group";

/** Consecutive row-by-row steps share a card, provided nothing else reads the rows in between. */
export function chains(spec: PipelineSpec): TypedStep[][] {
  const readers = new Map<string, number>();
  for (const step of spec.steps)
    for (const name of step.operation === "join" ? [step.input, step.right] : [step.input])
      readers.set(name, (readers.get(name) ?? 0) + 1);
  const result: TypedStep[][] = [];
  for (const step of spec.steps) {
    const chain = result.find((steps) => steps.at(-1)!.id === step.input);
    const open = chain && single(step) && single(chain[0]) && readers.get(step.input) === 1;
    if (open && spec.output.step !== step.input) chain.push(step);
    else result.push([step]);
  }
  return result;
}

export function height({ ports, lines, kind }: Pick<PipelineNode["data"], "ports" | "lines" | "kind">) {
  const rows = lines.length + (ports.length > 1 ? ports.length : 0) + 1;
  // The definition replaces its column count with a status, so each card keeps one closing row.
  return CARD.header + rows * CARD.row + (kind === "definition" ? 4 : 10);
}

type Logic = { spec?: PipelineSpec | null; plan?: PythonPlan | null };
export function pipelineGraph(inputs: ReturnType<typeof coverage>["inputs"], sources: Sources, { spec, plan }: Logic = {}) {
  const nodes: PipelineNode[] = [];
  const edges: Edge[] = [];

  function add(id: string, tone: Tone, data: Step, ports: PortLabel[] = [], lines: string[] = []) {
    nodes.push({ id, type: "step", position: { x: 0, y: 0 }, data: { ...data, tone, ports, lines } });
  }
  function connect(source: string, target: string, targetHandle: string, dashed = false) {
    edges.push({
      id: JSON.stringify([source, target, targetHandle]),
      source,
      target,
      targetHandle,
      style: { strokeDasharray: dashed ? "5 5" : undefined },
    });
  }
  function addTable(table: string) {
    const id = "raw:" + table;
    if (!nodes.some((node) => node.id === id)) add(id, "source", { kind: "source", table });
    return id;
  }

  // Without a spec or a plan the logic is installed SQL, which may read any input.
  const read = new Set(spec?.steps.flatMap((step) => (step.operation === "join" ? [step.input, step.right] : [step.input])));
  const checked = (name: string) =>
    spec
      ? Object.entries(spec.inputs)
          .filter(([child, input]) => child !== name && !read.has(name) && input.references?.[name])
          .map(([child]) => child)
      : [];
  const parents = new Map<string, string[]>();
  for (const { name } of inputs)
    for (const child of checked(name)) parents.set(child, [...(parents.get(child) ?? []), name]);

  const pending = new Set<string>();
  for (const { name, total, count } of inputs) {
    const source = sources[name];
    const lookups = source?.lookups ?? [];
    const references = parents.get(name) ?? [];
    const ports = [
      { id: "direct", label: "Source" },
      ...lookups.map((lookup, i) => ({ id: "lookup-" + i, label: lookup.effective ? "Time lookup" : "Exact lookup" })),
      ...references.map((parent) => ({ id: "reference-" + parent, label: "Must exist in " + parent })),
    ];
    const id = "map:" + name;
    add(id, lookups.length ? "join" : "transform", { kind: "mapping", input: name }, ports);
    if (!source?.table || count < total) pending.add(name);
    if (source?.table) {
      connect(addTable(source.table), id, "direct");
      lookups.forEach((lookup, i) => connect(addTable(lookup.table), id, "lookup-" + i));
    } else {
      add("empty:" + name, "empty", { kind: "empty", input: name });
      connect("empty:" + name, id, "direct", true);
    }
    for (const parent of references) connect("map:" + parent, id, "reference-" + parent, true);
  }

  let result: string;
  if (spec) {
    const groups = chains(spec);
    const node = (name: string) => {
      const chain = groups.find((steps) => steps.some((step) => step.id === name));
      return chain ? "step:" + chain.at(-1)!.id : "map:" + name;
    };
    for (const steps of groups) {
      const id = "step:" + steps.at(-1)!.id;
      const first = steps[0];
      const tone = first.operation === "join" ? "join" : first.operation === "group" ? "aggregate" : "transform";
      const lines = steps.map(explain);
      if (first.operation === "join") {
        add(id, tone, { kind: "step", steps }, [
          { id: "input", label: "Left dataset" },
          { id: "right", label: "Right dataset" },
        ], lines);
        connect(node(first.right), id, "right", pending.has(first.right));
      } else add(id, tone, { kind: "step", steps }, [{ id: "input", label: "Dataset" }], lines);
      connect(node(first.input), id, "input", pending.has(first.input));
    }
    result = node(spec.output.step);
  } else if (plan) {
    const node = (name: string) => (plan.steps.some((step) => step.id === name) ? "step:" + name : "map:" + name);
    for (const step of plan.steps) {
      const id = "step:" + step.id;
      add(id, "transform", { kind: "step", steps: [step] }, step.inputs.map((name) => ({ id: name, label: name })), [explain(step)]);
      for (const name of step.inputs) connect(node(name), id, name, pending.has(name));
    }
    result = node(plan.output);
  } else {
    add("query", "sql", { kind: "query" }, inputs.map(({ name }) => ({ id: name, label: name })), ["Steps not available"]);
    for (const { name } of inputs) connect("map:" + name, "query", name, pending.has(name));
    result = "query";
  }
  add("definition", "output", { kind: "definition" }, [{ id: "result", label: "Dataset" }]);
  connect(result, "definition", "result");
  return { nodes: arrange(nodes, edges), edges };
}

/** Place each step after everything it reads. React Flow anchors a card at its left edge and vertical center. */
function arrange(nodes: PipelineNode[], edges: Edge[]) {
  const graph = new Graph({ multigraph: true });
  graph.setGraph({ rankdir: "LR", nodesep: 28, ranksep: 48 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const { id, data } of nodes) graph.setNode(id, { width: CARD.width, height: height(data) });
  for (const { id, source, target } of edges) graph.setEdge(source, target, {}, id);
  layout(graph);
  const place = (id: string) => graph.node(id) as { x: number; y: number };
  return nodes.map((node) => {
    const { x, y } = place(node.id);
    // SQL reads its inputs by name, so its ports can follow the cards beside them.
    const above = (port: PortLabel) => place("map:" + port.id).y;
    const ports = node.data.kind === "query" ? node.data.ports.toSorted((a, b) => above(a) - above(b)) : node.data.ports;
    return { ...node, data: { ...node.data, ports }, position: { x: x - CARD.width / 2, y } };
  });
}

/** Older links name an upstream resource or a single step inside a card. */
export function findNode(nodes: PipelineNode[], selection: string) {
  const id = selection.replace(/^origin:/, "raw:");
  return nodes.find(
    ({ id: name, data }) => name === id || (data.kind === "step" && data.steps.some((step) => "step:" + step.id === id)),
  );
}

/** Everything that feeds the selected node or depends on it. */
export function related(edges: Edge[], id: string) {
  const found = new Set([id]);
  for (const [from, to] of [["source", "target"], ["target", "source"]] as const) {
    const queue = [id];
    while (queue.length) {
      const current = queue.pop()!;
      for (const edge of edges)
        if (edge[from] === current && !found.has(edge[to])) {
          found.add(edge[to]);
          queue.push(edge[to]);
        }
    }
  }
  return found;
}
