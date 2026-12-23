import { useLayoutEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { ReportGrid, useReportColumns } from "@/components/ui/report-grid";
import { cn } from "@/lib/utils";

type Row = Record<string, unknown>;
function compare(a: unknown, b: unknown) {
  if (a === b) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return typeof a === "number" && typeof b === "number"
    ? a - b
    : String(a).localeCompare(String(b), undefined, { numeric: true });
}

function EmptyRows({ columns, gridTemplateColumns }: { columns: { key: string }[]; gridTemplateColumns: string }) {
  const space = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLDivElement>(null);
  const [count, setCount] = useState(1);
  useLayoutEffect(() => {
    const area = space.current!;
    const row = first.current!;
    const measure = () => {
      const height = row.getBoundingClientRect().height;
      if (height) setCount(Math.max(1, Math.ceil(area.clientHeight / height)));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(area);
    observer.observe(row);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={space} aria-hidden="true" className="pointer-events-none relative min-h-0 flex-1 overflow-hidden">
      <div className="absolute inset-0">
        {Array.from({ length: count }, (_, index) => (
          <div
            key={index}
            ref={index === 0 ? first : undefined}
            className="grid h-8 border-b"
            style={{ gridTemplateColumns }}
          >
            {columns.map(({ key }) => (
              <div key={key} className="border-r" />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function Grid({
  rows,
  caption,
  fields,
  inspect,
  truncated,
  label,
}: {
  rows: Row[];
  caption?: string;
  fields?: string[];
  inspect?: (index: number) => void;
  truncated?: boolean;
  label?: string;
}) {
  const [widths, setWidths] = useState<Record<string, number>>({});
  const [sort, setSort] = useState<{ key: string; desc: boolean } | null>(null);
  const [selected, setSelected] = useState<{ key: string; index: number } | null>(null);
  const columns = [...new Set([...(fields ?? []), ...rows.flatMap((row) => Object.keys(row))])].map((key) => ({
    key,
    numeric: rows.some((row) => typeof row[key] === "number"),
  }));
  const { gridTemplateColumns, resizer } = useReportColumns(columns, widths, (key, width) =>
    setWidths((old) => ({ ...old, [key]: width })),
  );
  const order = rows.map((row, index) => ({ row, index }));
  if (sort) order.sort((a, b) => compare(a.row[sort.key], b.row[sort.key]) * (sort.desc ? -1 : 1));
  return (
    <div className="flex min-h-0 h-full flex-col isolate">
      {caption && (
        <div className="h-8 shrink-0 truncate px-4 text-xs leading-8 text-muted-foreground" title={caption}>
          {caption}
        </div>
      )}
      <div className="min-h-0 flex-1">
        <ReportGrid
          label={label ?? caption}
          gridTemplateColumns={gridTemplateColumns}
          headers={columns.map(({ key, numeric }) => {
            const current = sort?.key === key ? sort : null;
            const Icon = current ? (current.desc ? ArrowDown : ArrowUp) : ArrowUpDown;
            return (
              <div
                key={key}
                role="columnheader"
                aria-sort={current ? (current.desc ? "descending" : "ascending") : "none"}
                className="relative flex h-9 items-center border-r bg-muted px-2 text-xs"
              >
                <button
                  type="button"
                  title={"Sort by " + key}
                  className={cn(
                    "flex size-full cursor-pointer items-center gap-2 focus-visible:outline-ring",
                    numeric && "justify-end",
                  )}
                  onClick={() => setSort(current ? (current.desc ? null : { key, desc: true }) : { key, desc: false })}
                >
                  <span className="truncate">{key}</span>
                  <Icon className="size-3 shrink-0 text-muted-foreground" />
                </button>
                {resizer(key)}
              </div>
            );
          })}
        >
          {order.map(({ row, index }) => (
            <div
              role="row"
              key={index}
              className={cn(
                "grid min-h-8 shrink-0 border-b hover:bg-muted/50",
                selected?.index === index && "bg-primary/5",
              )}
              style={{ gridTemplateColumns }}
            >
              {columns.map(({ key, numeric }, i) => {
                const value = row[key];
                const display =
                  value === undefined
                    ? "—"
                    : value === null
                      ? "null"
                      : typeof value === "object"
                        ? JSON.stringify(value)
                        : String(value);
                return (
                  <div
                    key={key}
                    role="cell"
                    title={display}
                    onClick={() => setSelected({ index, key })}
                    className={cn(
                      "flex min-w-0 items-center gap-2 border-r px-2 py-1.5 text-xs [contain:inline-size]",
                      numeric && "justify-end tabular-nums",
                      value == null && "text-muted-foreground",
                      selected?.key === key && selected.index === index && "outline outline-primary -outline-offset-1",
                    )}
                  >
                    {i === 0 && inspect ? (
                      <button
                        className="truncate cursor-pointer underline underline-offset-2"
                        aria-label={"Inspect row " + (index + 1)}
                        onClick={() => inspect(index)}
                      >
                        {display}
                      </button>
                    ) : (
                      <span className="truncate">{display}</span>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
          <EmptyRows columns={columns} gridTemplateColumns={gridTemplateColumns} />
        </ReportGrid>
      </div>
      <div className="flex h-9 shrink-0 items-center gap-3 bg-muted px-3 text-sm">
        <span className="text-muted-foreground">
          {truncated && "First "}
          {rows.length.toLocaleString()} {rows.length === 1 ? "row" : "rows"} – {columns.length}{" "}
          {columns.length === 1 ? "column" : "columns"}
        </span>
      </div>
    </div>
  );
}
