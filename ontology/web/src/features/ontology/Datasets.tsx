import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowUpRight, ChevronRight, Search, Table2, Workflow } from "lucide-react";
import type { DatasetRead } from "@/api/generated";
import { getRunRowsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { matches } from "./catalog";
import { DatasetSchema } from "./DatasetSchema";
import type { ViewProps } from "./Definitions";
import type { Navigate } from "./App";
import { Grid } from "./Grid";
import { ErrorNotice, Loading, title } from "./shared";

function DatasetRows({ dataset }: { dataset: DatasetRead }) {
  const rows = useQuery({
    ...getRunRowsOptions({ path: { run_id: dataset.run_id }, query: { limit: 500 } }),
    staleTime: Infinity,
  });
  if (rows.error) return <ErrorNotice error={rows.error} retry={rows.refetch} />;
  if (!rows.data) return <Loading />;
  return (
    <Grid
      label={title(dataset.pipeline)}
      fields={[...dataset.output.key, ...Object.keys(dataset.output.fields)]}
      rows={rows.data.rows}
      truncated={rows.data.truncated}
    />
  );
}

function countLabel(fields: object, label: string) {
  const count = Object.keys(fields).length;
  return count + " " + label + (count === 1 ? "" : "s");
}

function matchesDataset(dataset: DatasetRead, search: string) {
  return matches(
    search,
    dataset.pipeline,
    ...Object.keys(dataset.output.fields),
    ...Object.values(dataset.measures).flatMap((m) => [m.description, m.unit, m.grain]),
  );
}

function DatasetPreview({ dataset, navigate }: { dataset?: DatasetRead; navigate: Navigate }) {
  const [schema, setSchema] = useState(false);
  return (
    <section className="flex h-[calc(100dvh-3.5rem)] min-w-0 flex-col">
      <header className="flex flex-wrap items-center gap-2 px-4 py-2.5">
        <Button variant="ghost" size="sm" onClick={() => navigate({ dataset: "" })}>
          <ArrowLeft />
          Datasets
        </Button>
        {dataset && (
          <>
            <h1 className="min-w-0 truncate border-l pl-3 text-base font-semibold">{title(dataset.pipeline)}</h1>
            <div className="ml-auto flex items-center gap-1">
              <Button variant="ghost" size="sm" onClick={() => setSchema(true)}>
                <Table2 />
                View schema
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate({ view: "pipelines", pipeline: dataset.pipeline, node: "" })}
              >
                <Workflow />
                View lineage
                <ArrowUpRight />
              </Button>
            </div>
          </>
        )}
      </header>
      {dataset ? (
        <div className="min-h-0 flex-1">
          <DatasetRows dataset={dataset} />
          {schema && <DatasetSchema pipeline={{ id: dataset.pipeline, ...dataset }} close={() => setSchema(false)} />}
        </div>
      ) : (
        <p role="status" className="p-5 text-muted-foreground">
          This dataset is unavailable.
        </p>
      )}
    </section>
  );
}

export default function Datasets({ items, route, navigate }: ViewProps) {
  const [search, setSearch] = useState("");
  const datasets = items.flatMap((item) => (item.kind === "Dataset" && item.publication ? [item.publication] : []));
  if (route.dataset) {
    const dataset = datasets.find((d) => d.pipeline === route.dataset);
    return <DatasetPreview key={dataset?.run_id} dataset={dataset} navigate={navigate} />;
  }

  const names = new Map<string, number>();
  for (const d of datasets) {
    const name = title(d.pipeline);
    names.set(name, (names.get(name) ?? 0) + 1);
  }
  const visible = datasets.filter((d) => matchesDataset(d, search));
  return (
    <section className="mx-auto w-full min-w-0 max-w-6xl space-y-6 p-5 lg:p-8">
      <header className="flex flex-wrap items-center gap-3">
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Back to lineage"
          onClick={() => navigate({ view: "pipelines" })}
        >
          <ArrowLeft />
        </Button>
        <h1 className="text-2xl font-semibold tracking-tight">Datasets</h1>
        <div className="relative ml-auto w-full sm:max-w-80">
          <Search className="absolute left-2.5 top-2 size-4 text-muted-foreground" />
          <Input
            type="search"
            aria-label="Search datasets"
            placeholder="Search datasets, columns or measures…"
            className="pl-8"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
      </header>
      {!visible.length ? (
        <p role="status" className="py-8 text-muted-foreground">
          {datasets.length ? "No matching datasets." : "No datasets have been published."}
        </p>
      ) : (
        <div className="overflow-hidden rounded-lg border">
          <Table aria-label="Published datasets">
            <TableHeader className="bg-muted/50">
              <TableRow>
                <TableHead>Dataset</TableHead>
                <TableHead>Primary key</TableHead>
                <TableHead className="hidden sm:table-cell">Columns</TableHead>
                <TableHead className="hidden sm:table-cell">Measures</TableHead>
                <TableHead>
                  <span className="sr-only">Lineage</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {visible.map(({ pipeline, output, measures }) => (
                <TableRow key={pipeline}>
                  <TableCell>
                    <Button variant="link" className="px-0" onClick={() => navigate({ dataset: pipeline })}>
                      <Table2 className="text-muted-foreground" />
                      {names.get(title(pipeline)) === 1 ? title(pipeline) : pipeline}
                      <ChevronRight className="text-muted-foreground" />
                    </Button>
                    <div className="text-xs text-muted-foreground sm:hidden">
                      {countLabel(output.fields, "column")} · {countLabel(measures, "measure")}
                    </div>
                  </TableCell>
                  <TableCell>{output.key.join(", ")}</TableCell>
                  <TableCell className="hidden sm:table-cell">{Object.keys(output.fields).length}</TableCell>
                  <TableCell className="hidden sm:table-cell">{Object.keys(measures).length}</TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => navigate({ view: "pipelines", pipeline, node: "" })}
                    >
                      <Workflow />
                      <span className="max-sm:sr-only">View lineage</span>
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}
