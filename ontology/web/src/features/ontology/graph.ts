import type { Edge, Node } from "@xyflow/react";
import type { coverage, Sources } from "./mapping";

type Step =
  | { kind: "origin"; table: string }
  | { kind: "source"; table: string }
  | { kind: "empty"; input: string }
  | { kind: "mapping"; input: string }
  | { kind: "definition" };

export type PipelineNode = Node<Step, "step">;

// Each input owns one lane. Reserve extra rows for its lookup tables, but
// give a table used by several rules a single node with multiple outgoing edges.
export function pipelineGraph(
  inputs: ReturnType<typeof coverage>["inputs"],
  sources: Sources,
  origins: ReadonlyMap<string, unknown> = new Map(),
) {
  const nodes: PipelineNode[] = [];
  const edges: Edge[] = [];
  const tables = new Set<string>();
  const pitch = 116;
  let top = 0;

  function add(id: string, data: Step, x: number, y: number) {
    nodes.push({ id, type: "step", position: { x, y }, data });
  }
  function connect(source: string, target: string, targetHandle: string, pending = false) {
    edges.push({
      id: JSON.stringify([source, target, targetHandle]),
      source,
      target,
      targetHandle,
      style: { strokeWidth: 1.8, stroke: "var(--color-slate-400)", strokeDasharray: pending ? "5 5" : undefined },
    });
  }
  for (const { name, total, count } of inputs) {
    const source = sources[name];
    const mapping = "map:" + name;
    const start = top;
    function connectTable(table: string, handle: string) {
      const id = "raw:" + table;
      if (!tables.has(table)) {
        tables.add(table);
        if (origins.has(table)) {
          add("origin:" + table, { kind: "origin", table }, -300, top + pitch / 2);
          connect("origin:" + table, id, "ingestion");
        }
        add(id, { kind: "source", table }, 0, top + pitch / 2);
        top += pitch;
      }
      connect(id, mapping, handle);
    }
    if (source?.table) {
      connectTable(source.table, "direct");
      source.lookups?.forEach((lookup, i) => connectTable(lookup.table, "lookup-" + i));
    } else {
      const empty = "empty:" + name;
      add(empty, { kind: "empty", input: name }, 0, top + pitch / 2);
      connect(empty, mapping, "direct", true);
      top += pitch;
    }
    top = Math.max(top, start + pitch + (source?.lookups?.length ?? 0) * 32);
    add(mapping, { kind: "mapping", input: name }, 320, (start + top) / 2);
    connect(mapping, "definition", name, !source?.table || count < total);
  }
  add("definition", { kind: "definition" }, 640, top / 2);
  return { nodes, edges };
}
