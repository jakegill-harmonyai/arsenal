import { createContext, use } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import { GraphCanvas } from "./GraphCanvas";
import { Clock3, GitMerge, CircleDashed, Table2, Waypoints } from "lucide-react";
import { SourceIcon, connectionName, connectorName } from "./ingestion";
import type { PipelineDefinition, SyncRead } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { describe, type coverage, type Sources } from "./mapping";
import type { pipelineGraph, PipelineNode } from "./graph";
import { FieldIcon, outputIcons, title, useSource } from "./shared";

type Props = {
  outputName: string;
  refreshLabel?: string;
  kind: keyof typeof outputIcons;
  pipeline: PipelineDefinition;
  stats: ReturnType<typeof coverage>;
  sources: Sources;
  origins: ReadonlyMap<string, SyncRead>;
  active: string;
  topology: ReturnType<typeof pipelineGraph>;
  select: (node: string) => void;
};

const GraphContext = createContext<Props | null>(null);
const card =
  "pointer-events-auto nopan relative block w-56 h-auto p-0 text-left bg-card text-card-foreground shadow-sm border-border rounded-lg";
const heading = "flex items-center gap-2 px-3 py-2.5 border-b font-semibold";
const detail = "flex items-center gap-1.5 px-3 py-2 text-xs font-normal text-muted-foreground";

function Port({ id, top }: { id?: string; top?: string }) {
  return (
    <Handle
      id={id}
      type={id ? "target" : "source"}
      position={id ? Position.Left : Position.Right}
      style={{ top }}
      className="size-2.5 rounded-full border-2 border-slate-400 bg-card"
    />
  );
}

function OriginNode({ table }: { table: string }) {
  const { select, active, origins } = use(GraphContext)!;
  const sync = origins.get(table)!;
  const id = "origin:" + table;
  const name = title(sync.resource);
  const connection = connectionName(sync.connection);
  const connector = connectorName(sync.connector, sync.format);
  return (
    <Button
      variant="outline"
      className={cn(card, active === id && "border-primary ring-2 ring-primary/15")}
      aria-pressed={active === id}
      aria-label={"Inspect source " + connection + " · " + name}
      title={sync.connection + "." + sync.resource}
      onClick={() => select(id)}
    >
      <span className={heading}>
        <SourceIcon connector={sync.connector} />
        <span className="truncate">{name}</span>
      </span>
      <span className={detail}>
        <span className="truncate">
          {connection} · {connector}
        </span>
      </span>
      <Port />
    </Button>
  );
}

function TableNode({ table }: { table: string }) {
  const { select, active, origins } = use(GraphContext)!;
  const selected = active === "raw:" + table;
  const meta = useSource(table, selected);
  const count = Object.keys(meta.data?.fields ?? {}).length;
  return (
    <Button
      variant="outline"
      className={cn(card, selected && "border-primary ring-2 ring-primary/15")}
      aria-pressed={selected}
      aria-label={"Inspect " + table}
      title={table}
      onClick={() => select("raw:" + table)}
    >
      {origins.has(table) && <Port id="ingestion" />}
      <span className={heading}>
        <Table2 className="text-teal-600" />
        <span className="truncate">{table}</span>
      </span>
      <span className={detail}>
        {meta.error
          ? "Schema unavailable"
          : meta.data
            ? count + (count === 1 ? " column" : " columns")
            : "Reading schema…"}
      </span>
      <Port />
    </Button>
  );
}

function TransformNode({ input }: { input: string }) {
  const { active, select, sources, stats } = use(GraphContext)!;
  const source = sources[input];
  const { count, total, skipped } = stats.inputs.find((s) => s.name === input)!;
  const direct = Object.keys(source?.columns ?? {}).length;
  return (
    <Button
      variant="outline"
      className={cn(
        card,
        active === "map:" + input && "border-blue-500 ring-2 ring-blue-500/15",
        !source?.table && "border-dashed",
      )}
      aria-label={"Inspect transformation " + input}
      aria-pressed={active === "map:" + input}
      onClick={() => select("map:" + input)}
    >
      <span className={heading}>
        <Waypoints className="text-blue-600" />
        <span className="truncate" title={input}>
          Map {input}
        </span>
        <span className="ml-auto text-xs font-normal tabular-nums text-muted-foreground">
          {count}/{total}
        </span>
      </span>
      <span className={cn(detail, source?.lookups?.length && "relative")}>
        <Port id="direct" />
        {skipped
          ? "Optional input"
          : !source?.table
            ? "Source required"
            : direct + (direct === 1 ? " direct field" : " direct fields")}
      </span>
      {source?.lookups?.map((lookup, index) => {
        const Icon = lookup.effective ? Clock3 : GitMerge;
        const fields = Object.keys(lookup.columns);
        return (
          <span
            key={index}
            className={cn(detail, "relative border-t")}
            title={fields.map((field) => field + " ← " + describe(source, field)).join("\n")}
          >
            <Port id={"lookup-" + index} />
            <Icon className="size-3.5 text-violet-600" />
            {lookup.effective ? "Time lookup" : "Exact lookup"}
            <span className="truncate text-foreground">→ {fields.join(", ")}</span>
          </span>
        );
      })}
      <Port />
    </Button>
  );
}

function OutputIcon({ kind }: Pick<Props, "kind">) {
  const Icon = outputIcons[kind];
  return <Icon className={kind === "Dataset" ? "text-teal-600" : "text-violet-600"} />;
}

function DefinitionNode() {
  const { pipeline, outputName: name, kind, refreshLabel, stats, select, active } = use(GraphContext)!;
  const fields = Object.entries(pipeline.output.fields);
  return (
    <Button
      variant="outline"
      className={cn(card, active === "definition" && "border-primary ring-2 ring-primary/15")}
      aria-pressed={active === "definition"}
      aria-label={"Inspect output " + name}
      onClick={() => select("definition")}
    >
      <span className={heading} title={name}>
        <OutputIcon kind={kind} />
        <span className="truncate">{name}</span>
      </span>
      <span className="block space-y-2 px-3 py-2.5">
        {fields.slice(0, 5).map(([field, type]) => (
          <span className="flex items-center gap-2 text-xs font-normal" key={field} title={field + " · " + type}>
            <FieldIcon type={type} primary={pipeline.output.key.includes(field)} />
            <span className="truncate">{field}</span>
          </span>
        ))}
        {fields.length > 5 && (
          <span className="block text-xs text-muted-foreground">+ {fields.length - 5} more fields</span>
        )}
      </span>
      <span className={cn(detail, "border-t")}>
        <span className="truncate">{kind}</span>
        {refreshLabel && (
          <span
            className={cn("ml-auto truncate", ["Blocked", "Stale input"].includes(refreshLabel) && "text-destructive")}
          >
            {refreshLabel}
          </span>
        )}
      </span>
      {stats.inputs.map(({ name }, index) => (
        <Port key={name} id={name} top={((index + 1) / (stats.inputs.length + 1)) * 100 + "%"} />
      ))}
    </Button>
  );
}

function StepNode({ data }: NodeProps<PipelineNode>) {
  const { select, active, stats } = use(GraphContext)!;
  switch (data.kind) {
    case "origin":
      return <OriginNode table={data.table} />;
    case "source":
      return <TableNode table={data.table} />;
    case "mapping":
      return <TransformNode input={data.input} />;
    case "definition":
      return <DefinitionNode />;
    case "empty":
      return (
        <Button
          variant="outline"
          className={cn(card, "border-dashed", active === "empty:" + data.input && "ring-2 ring-primary/15")}
          aria-pressed={active === "empty:" + data.input}
          onClick={() => select("empty:" + data.input)}
        >
          <span className={heading}>
            <CircleDashed />
            {stats.omitted.includes(data.input) ? "Optional input omitted" : "No source configured"}
          </span>
          <span className={detail}>
            <span className="truncate">For {title(data.input)}</span>
          </span>
          <Port />
        </Button>
      );
  }
}

const nodeTypes = { step: StepNode };
export function MappingGraph(props: Props) {
  const { nodes, edges } = props.topology;
  const active = props.active;
  return (
    <GraphContext.Provider value={props}>
      <GraphCanvas
        key={JSON.stringify([props.sources, nodes.map((node) => node.id)])}
        name="Mapping graph"
        defaultNodes={nodes}
        nodeTypes={nodeTypes}
        onPaneClick={() => props.select("")}
        edges={edges.map((edge) =>
          edge.source === active || edge.target === active
            ? { ...edge, style: { ...edge.style, stroke: "var(--color-blue-500)" } }
            : edge,
        )}
      />
    </GraphContext.Provider>
  );
}
