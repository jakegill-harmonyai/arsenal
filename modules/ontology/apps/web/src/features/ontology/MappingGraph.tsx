import { createContext, use, useState, type ReactNode } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  ChevronDown,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Clock3,
  Code2,
  Combine,
  ListFilter,
  Sigma,
  Table2,
  type LucideIcon,
} from "lucide-react";
import type { PipelineDefinition, StepRead, SyncRead } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { GraphCanvas } from "./GraphCanvas";
import { connectionName, connectorName } from "./ingestion";
import { describe, publisher, type coverage, type Sources } from "./mapping";
import { CARD, findNode, height, related, type pipelineGraph, type PipelineNode, type PortLabel, type Tone } from "./graph";
import { outputIcons, title, useSource } from "./shared";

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
  steps: Record<string, StepRead>;
  rows: Record<string, number>;
  select: (node: string) => void;
};

// White text needs at least 4.5:1 contrast on every filled header.
export const tones: Record<Exclude<Tone, "empty">, { label: string; Icon: LucideIcon; header?: string; icon: string }> = {
  source: { label: "Source data", Icon: Table2, icon: "text-sky-600 dark:text-sky-400" },
  transform: { label: "Transforms", Icon: ListFilter, header: "#3a7d22", icon: "text-blue-600 dark:text-blue-400" },
  join: { label: "Joins", Icon: Combine, header: "#00756c", icon: "text-violet-600 dark:text-violet-400" },
  aggregate: { label: "Aggregates", Icon: Sigma, header: "#935610", icon: "text-amber-700 dark:text-amber-500" },
  sql: { label: "Installed SQL", Icon: Code2, header: "#5f6b7c", icon: "text-slate-600 dark:text-slate-300" },
  output: { label: "Outputs", Icon: Table2, header: "#1264a3", icon: "text-sky-700 dark:text-sky-400" },
};

const GraphContext = createContext<(Props & { selected?: string; visible?: Set<string> }) | null>(null);
const plural = (count: number, noun: string) => count.toLocaleString() + " " + noun + (count === 1 ? "" : "s");

function Port({ id, top }: { id?: string; top?: number }) {
  return (
    <Handle
      id={id}
      type={id ? "target" : "source"}
      position={id ? Position.Left : Position.Right}
      style={{ top }}
      className={cn("size-2.5! rounded-full! border-[1.5px]! border-slate-500!", id ? "bg-slate-400!" : "bg-white!")}
    />
  );
}

function Row({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <span className={cn("relative flex h-6 items-center gap-1.5 px-3 text-xs", className)} title={title}>
      {children}
    </span>
  );
}

type CardProps = {
  id: string;
  data: PipelineNode["data"];
  name: string;
  label: string;
  hint?: string;
  Icon?: LucideIcon;
  closing: ReactNode;
};
function Card({ id, data, name, label, hint, Icon, closing }: CardProps) {
  const { select, selected, visible } = use(GraphContext)!;
  const tone = data.tone === "empty" ? undefined : tones[data.tone];
  const Glyph = Icon ?? tone?.Icon ?? CircleDashed;
  const several = data.ports.length > 1;
  return (
    <Button
      variant="outline"
      aria-label={label}
      aria-pressed={selected === id}
      onClick={() => select(id)}
      style={{ width: CARD.width, height: height(data) }}
      className={cn(
        "pointer-events-auto nopan relative flex flex-col items-stretch justify-start gap-0 rounded-[3px] border-slate-400/70 bg-card p-0 text-left font-normal text-card-foreground shadow-[0_1px_2px_rgb(17_20_24/0.15)] hover:bg-card dark:bg-card dark:hover:bg-card",
        data.tone === "empty" && "border-dashed",
        selected === id && "border-slate-900 ring-1 ring-slate-900 dark:border-slate-100 dark:ring-slate-100",
        visible && !visible.has(id) && "opacity-40 focus-visible:opacity-100",
      )}
    >
      <span className="flex shrink-0 border-b border-slate-400/50" style={{ height: CARD.header }} title={hint ?? name}>
        <span className="flex w-9 shrink-0 items-center justify-center rounded-tl-[2px] border-r border-slate-400/30 bg-slate-100 dark:bg-slate-800">
          <Glyph className={cn("size-4", tone?.icon ?? "text-slate-500")} aria-hidden />
        </span>
        <span
          className={cn("flex min-w-0 flex-1 items-center rounded-tr-[2px] px-2.5 font-heading text-[13px] font-semibold", tone?.header && "text-white")}
          style={{ background: tone?.header }}
        >
          <span className="truncate">{name}</span>
        </span>
      </span>
      <span className={cn("block", data.kind !== "definition" && "pt-1")}>
        {data.lines.map((line) => (
          <Row key={line} title={line}>
            <span className="truncate">{line}</span>
          </Row>
        ))}
        {data.kind !== "definition" && <Row className="text-muted-foreground">{closing}</Row>}
        {several && data.ports.map((port, index) => <PortRow key={port.id} port={port} output={index === 0} />)}
        {data.kind === "definition" && closing}
      </span>
      {!several && data.ports.map((port) => <Port key={port.id} id={port.id} top={CARD.header} />)}
      {!several && data.kind !== "definition" && <Port top={CARD.header} />}
    </Button>
  );
}

function PortRow({ port, output }: { port: PortLabel; output: boolean }) {
  return (
    <Row className="text-[11px] text-muted-foreground" title={port.label}>
      <Port id={port.id} />
      <span className="truncate">{port.label}</span>
      {output && (
        <>
          <span className="ml-auto">Dataset</span>
          <Port />
        </>
      )}
    </Row>
  );
}

/** Rows removed by a filter read as a share of what arrived. */
export function size(columns: number, rows?: number, before?: number) {
  const parts = [plural(columns, "column")];
  if (rows !== undefined && before !== undefined && rows !== before)
    parts.push(rows.toLocaleString() + " of " + plural(before, "row"));
  else if (rows !== undefined) parts.push(plural(rows, "row"));
  return parts.join(" · ");
}

function SourceCard({ id, data, table }: { id: string; data: PipelineNode["data"]; table: string }) {
  const { origins } = use(GraphContext)!;
  const sync = origins.get(table);
  const meta = useSource(table, false);
  const connector = sync && connectorName(sync.connector, sync.format);
  const published = publisher(table);
  return (
    <Card
      {...{ id, data }}
      name={sync ? title(sync.resource) : published ? title(published) : table}
      label={"Inspect " + table}
      hint={sync ? table + " from " + connectionName(sync.connection) : published ? "The current result of " + published : table}
      closing={
        <span className="truncate">
          {meta.error
            ? "Schema unavailable"
            : meta.data
              ? [plural(Object.keys(meta.data.fields).length, "column"), connector ?? (published && "Pipeline result")].filter(Boolean).join(" · ")
              : "Reading schema…"}
        </span>
      }
    />
  );
}

function OutputStatus({ label }: { label?: string }) {
  const failed = label === "Blocked" || label === "Stale input";
  const Icon = failed ? CircleAlert : label === "Current" ? CircleCheck : CircleDashed;
  return (
    <Row className={cn("font-medium", failed ? "text-destructive" : "text-muted-foreground")}>
      <Icon className={cn("size-3.5", label === "Current" && "text-emerald-700 dark:text-emerald-500")} aria-hidden />
      {label ?? "Checking status…"}
    </Row>
  );
}

function StepNode({ id, data }: NodeProps<PipelineNode>) {
  const { pipeline, outputName, kind, refreshLabel, sources, stats, steps, rows } = use(GraphContext)!;
  switch (data.kind) {
    case "source":
      return <SourceCard {...{ id, data }} table={data.table} />;
    case "mapping": {
      const { input } = data;
      const { count, total, skipped } = stats.inputs.find((item) => item.name === input)!;
      const source = sources[input];
      const dated = source?.lookups?.some((lookup) => lookup.effective);
      return (
        <Card
          {...{ id, data }}
          name={"Map " + input}
          label={"Inspect transformation " + input}
          hint={Object.keys(pipeline.inputs[input].fields)
            .map((field) => field + " ← " + describe(source, field))
            .join("\n")}
          Icon={dated ? Clock3 : undefined}
          closing={
            skipped ? (
              "Optional input"
            ) : !source?.table ? (
              "Source required"
            ) : count < total ? (
              <span className="text-destructive">{count + " of " + total + " columns mapped"}</span>
            ) : (
              <span className="truncate">{size(total, rows[input])}</span>
            )
          }
        />
      );
    }
    case "step": {
      const last = data.steps.at(-1)!;
      const first = data.steps[0];
      const filtered = data.steps.some((step) => step.operation === "filter" || (step.operation === "project" && step.distinct));
      const before = filtered && "input" in first ? rows[first.input] : undefined;
      const text = size(Object.keys(steps[last.id]?.fields ?? {}).length, rows[last.id], before);
      return (
        <Card
          {...{ id, data }}
          name={title(last.id)}
          label={"Inspect step " + title(last.id)}
          closing={<span className="truncate" title={text}>{text}</span>}
        />
      );
    }
    case "query":
      return (
        <Card
          {...{ id, data }}
          name="Installed SQL"
          label="Inspect installed SQL"
          hint="An operator installed this query, so its steps are not available here."
          closing={plural(Object.keys(pipeline.output.fields).length, "column")}
        />
      );
    case "definition":
      return (
        <Card
          {...{ id, data }}
          name={outputName}
          label={"Inspect output " + outputName}
          Icon={outputIcons[kind]}
          closing={<OutputStatus label={refreshLabel} />}
        />
      );
    case "empty":
      return (
        <Card
          {...{ id, data }}
          name={stats.omitted.includes(data.input) ? "Input omitted" : "No source"}
          label={"Inspect missing source for " + data.input}
          closing={<span className="truncate">For {title(data.input)}</span>}
        />
      );
  }
}

function Legend({ nodes }: { nodes: PipelineNode[] }) {
  const [open, setOpen] = useState(() => matchMedia("(min-width: 640px)").matches);
  const entries = Object.entries(tones)
    .map(([tone, style]) => ({ ...style, count: nodes.filter((node) => node.data.tone === tone).length }))
    .filter((entry) => entry.count);
  return (
    <div className="absolute top-3 right-3 z-10 rounded-[3px] border border-slate-400/50 bg-background text-xs shadow-sm">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex h-8 w-full cursor-pointer items-center justify-between gap-6 px-3 font-medium focus-visible:outline-2 focus-visible:outline-ring"
      >
        Legend
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <ul className="grid grid-cols-2 gap-x-4 gap-y-1.5 px-3 pb-2.5 max-sm:grid-cols-1">
          {entries.map(({ label, header, count }) => (
            <li key={label} className="flex items-center gap-1.5">
              <span className="size-3 rounded-[2px] border border-slate-400/70 bg-card" style={{ background: header }} aria-hidden />
              {label} <span className="text-muted-foreground">({count})</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const nodeTypes = { step: StepNode };
export function MappingGraph(props: Props) {
  const { nodes, edges } = props.topology;
  const selected = findNode(nodes, props.active)?.id;
  const visible = selected ? related(edges, selected) : undefined;
  return (
    <GraphContext.Provider value={{ ...props, selected, visible }}>
      <GraphCanvas
        key={JSON.stringify([props.sources, nodes.map((node) => node.id)])}
        name="Mapping graph"
        plain
        focus={selected}
        overlay={<Legend nodes={nodes} />}
        defaultNodes={nodes}
        nodeTypes={nodeTypes}
        onPaneClick={() => props.select("")}
        edges={edges.map((edge) => {
          const shown = visible?.has(edge.source) && visible.has(edge.target);
          return {
            ...edge,
            className: shown ? "text-slate-600 dark:text-slate-300" : "text-slate-400 dark:text-slate-500",
            style: {
              ...edge.style,
              strokeWidth: 2,
              stroke: "currentColor",
              opacity: visible && !shown ? 0.4 : undefined,
            },
          };
        })}
      />
    </GraphContext.Provider>
  );
}
