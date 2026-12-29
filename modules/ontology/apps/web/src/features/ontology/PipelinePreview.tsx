import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronUp, Database, Search, Table2 } from "lucide-react";
import type { PipelineDefinition, StepRead, SyncRead } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { matches } from "./catalog";
import { explain, origin, type PipelineNode } from "./graph";
import { connectionName } from "./ingestion";
import { brief, describe, type Sources } from "./mapping";
import { FieldIcon, title, useSource } from "./shared";

type Column = { name: string; type: string; key?: boolean; note?: string; hint?: string };
type Selection = PipelineNode["data"];

type ColumnProps = { pipeline: PipelineDefinition; sources: Sources; steps: Record<string, StepRead>; step: string };
function columnsOf(data: Selection, { pipeline, sources, steps, step }: ColumnProps): Column[] {
  if (data.kind === "mapping") {
    const input = pipeline.inputs[data.input];
    return Object.entries(input.fields).map(([name, type]) => ({
      name,
      type,
      key: input.key.includes(name),
      note: brief(sources[data.input], name),
      hint: describe(sources[data.input], name),
    }));
  }
  if (data.kind === "step") {
    const operation = data.steps.find((item) => item.id === step)!;
    const relation = steps[step];
    return Object.entries(relation?.fields ?? {}).map(([name, type]) => ({
      name,
      type,
      key: relation.key?.includes(name),
      note: origin(operation, name),
    }));
  }
  const { output, measures } = pipeline;
  return Object.entries(output.fields).map(([name, type]) => ({
    name,
    type,
    key: output.key.includes(name),
    note: measures[name]?.description,
  }));
}

function ColumnList({ columns }: { columns: Column[] }) {
  const [term, setTerm] = useState("");
  const shown = columns.filter((column) => matches(term, column.name, column.hint ?? column.note));
  const label = "Search " + columns.length + (columns.length === 1 ? " column" : " columns");
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <label className="relative m-2 block shrink-0">
        <Search className="absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden />
        <Input
          type="search"
          size="sm"
          className="rounded-[3px] pl-7"
          aria-label={label}
          placeholder={label + "…"}
          value={term}
          onChange={(event) => setTerm(event.target.value)}
        />
      </label>
      <ul aria-label="Columns" className="min-h-0 flex-1 overflow-y-auto border-t">
        {shown.map(({ name, type, key, note, hint }) => (
          <li key={name} className="flex items-start gap-2 border-b px-3 py-1.5 text-xs" title={hint ?? note}>
            <FieldIcon type={type} primary={key} />
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium">{name}</span>
              {note && <span className="block truncate text-muted-foreground">{note}</span>}
            </span>
            <span className="max-w-28 truncate text-muted-foreground" title={type}>
              {type
                .replace(/^Decimal\(precision=(\d+), scale=(\d+)\)$/, "Decimal($1, $2)")
                .replace(/^Datetime\(time_unit='(\w+)', time_zone=None\)$/, "Datetime($1)")}
            </span>
          </li>
        ))}
        {!shown.length && <li className="px-3 py-2 text-xs text-muted-foreground">No matching columns</li>}
      </ul>
    </div>
  );
}

function SourceColumns({ table }: { table: string }) {
  const fields = useSource(table, false).data?.fields ?? {};
  return <ColumnList key={table} columns={Object.entries(fields).map(([name, type]) => ({ name, type }))} />;
}

type Props = Omit<ColumnProps, "step"> & {
  selection?: Selection;
  /** The step to show when a card holds several. */
  step: string;
  name: string;
  sync?: SyncRead;
  select: (node: string) => void;
  children: ReactNode;
};
export function PipelinePreview({ selection, step, name, sync, select, children, ...definition }: Props) {
  const [open, setOpen] = useState(true);
  const expanded = open && !!selection;
  const Icon = expanded ? ChevronDown : ChevronUp;
  return (
    <section
      aria-label="Data preview"
      className={cn("flex shrink-0 flex-col border-t border-slate-400/50 bg-background", expanded && "h-[40%] min-h-52")}
    >
      <div className="flex h-9 shrink-0 items-center gap-2 border-b px-3 text-sm">
        <Table2 className="size-4 text-muted-foreground" aria-hidden />
        <h2 className="shrink-0 font-medium">Data preview</h2>
        {selection && <span className="truncate text-muted-foreground">{name}</span>}
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {sync && (
            <Button
              variant="ghost"
              size="xs"
              aria-label={"Inspect source " + connectionName(sync.connection) + " · " + title(sync.resource)}
              onClick={() => select("origin:" + sync.destination)}
            >
              <Database />
              Source details
            </Button>
          )}
          <Button
            variant="ghost"
            size="icon-xs"
            aria-expanded={expanded}
            aria-label={expanded ? "Collapse data preview" : "Expand data preview"}
            onClick={() => {
              setOpen(!expanded);
              if (!selection) select("definition");
            }}
          >
            <Icon />
          </Button>
        </div>
      </div>
      {expanded && (
        <div className="flex min-h-0 flex-1">
          {selection.kind !== "empty" && (
            <div className="flex w-72 shrink-0 flex-col border-r max-md:hidden">
              {selection.kind === "step" && selection.steps.length > 1 && (
                <div role="group" aria-label="Steps in this transform" className="shrink-0 border-b p-1.5">
                  {selection.steps.map((item, index) => (
                    <button
                      key={item.id}
                      type="button"
                      aria-pressed={item.id === step}
                      onClick={() => item.id !== step && select("step:" + item.id)}
                      className="flex w-full cursor-pointer items-center gap-2 rounded-[3px] px-1.5 py-1 text-left text-xs hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring aria-pressed:bg-muted aria-pressed:font-medium"
                    >
                      <span className="text-muted-foreground tabular-nums">{index + 1}</span>
                      <span className="truncate">{explain(item)}</span>
                    </button>
                  ))}
                </div>
              )}
              {selection.kind === "source" ? (
                <SourceColumns table={selection.table} />
              ) : (
                <ColumnList key={name + step} columns={columnsOf(selection, { ...definition, step })} />
              )}
            </div>
          )}
          <div className="min-h-0 min-w-0 flex-1">{children}</div>
        </div>
      )}
    </section>
  );
}
