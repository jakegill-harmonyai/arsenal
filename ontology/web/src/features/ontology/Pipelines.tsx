import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Database, History, Plug, Table2 } from "lucide-react";
import type { PipelineDefinition } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { DefinitionPicker, ErrorNotice, Loading, label, title } from "./shared";
import { loadGraph } from "./api";
import { DatasetSchema } from "./DatasetSchema";
import { MappingGraph } from "./MappingGraph";
import { pipelineGraph } from "./graph";
import { coverage } from "./mapping";
import { useSyncs, originsFor } from "./ingestion";
import { SourceDetails } from "./SourceDetails";
import { Preview } from "./Preview";
import { readiness, useRefresh } from "./Refresh";
import { RunHistory } from "./Runs";
import type { ViewProps } from "./Definitions";

type Props = ViewProps & { pipeline: PipelineDefinition };
export default function Pipelines({ items, route, navigate, pipeline }: Props) {
  const [dialog, setDialog] = useState<"history" | "schema" | null>(null);
  const path = { pipeline: pipeline.id };
  const outputs = items.filter((d) => d.pipeline.id === pipeline.id);
  const current = outputs.find((d) => d.name === route.resource) ?? outputs[0];
  const publication = current.publication;
  const refresh = useRefresh(pipeline.id, publication);
  const query = useQuery({
    queryKey: ["graph", path, publication?.run_id],
    queryFn: ({ signal }) => loadGraph(path, publication, signal),
    staleTime: 30000,
  });
  const graph = query.data;
  const stats = coverage(pipeline, graph?.sources ?? {});
  const syncs = useSyncs();
  const origins = originsFor(syncs.data ?? [], graph?.run?.inputs);
  const topology = pipelineGraph(stats.inputs, graph?.sources ?? {}, origins);
  const step = topology.nodes.find((n) => n.id === route.node)?.data;
  const select = (node: string) => {
    if (!node && !route.node) return;
    navigate({ pipeline: pipeline.id, node: node === route.node ? "" : node });
  };
  return (
    <div className="flex h-[calc(100dvh-3.5rem)] min-w-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <DefinitionPicker
            lineage
            current={current}
            items={items}
            open={(d) => navigate({ pipeline: d.pipeline.id, resource: d.name, node: "" })}
          />
          <span className="shrink-0 border-l pl-3 text-sm text-muted-foreground" title={pipeline.id}>
            {title(pipeline.id) !== label(current) && <span className="max-sm:hidden">{title(pipeline.id)} · </span>}
            Lineage
          </span>
        </div>
        <div className="ml-auto flex flex-wrap items-center justify-end gap-1">
          <Button variant="ghost" size="sm" onClick={() => navigate({ view: "connections" })}>
            <Plug />
            Connections
          </Button>
          <Button variant="ghost" size="sm" onClick={() => navigate({ view: "datasets" })}>
            <Database />
            Datasets
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setDialog("history")}>
            <History />
            Run history
          </Button>
          {current.kind === "Dataset" ? (
            <Button variant="outline" size="sm" onClick={() => setDialog("schema")}>
              <Table2 />
              View schema
            </Button>
          ) : (
            <Button
              variant="outline"
              size="sm"
              onClick={() => navigate({ view: "ontology", resource: current.name, pipeline: pipeline.id })}
            >
              View definition
              <ArrowUpRight />
            </Button>
          )}
        </div>
      </div>
      {syncs.error && <ErrorNotice error={syncs.error} retry={syncs.refetch} />}
      {query.error ? (
        <ErrorNotice error={query.error} retry={query.refetch} />
      ) : !graph || syncs.isPending ? (
        <Loading />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col">
          <div
            className="min-h-0 flex-1"
            onKeyDown={(event) => {
              if (step && event.key === "Escape") select("");
            }}
          >
            <MappingGraph
              {...{ pipeline, stats, select, topology, origins }}
              refreshLabel={
                refresh.error
                  ? "Status unavailable"
                  : refresh.pending
                    ? undefined
                    : refresh.policy
                      ? readiness(refresh.policy)
                      : "Manual"
              }
              outputName={label(current)}
              kind={current.kind}
              sources={graph.sources}
              active={route.node}
            />
          </div>
          {step?.kind === "origin" ? (
            <SourceDetails
              key={step.table}
              sync={origins.get(step.table)!}
              published={graph.run?.inputs[step.table]}
              publication={publication}
              policy={refresh.error ? undefined : refresh.policy}
              close={() => select("")}
            />
          ) : (
            step && (
              <div className="h-[35%] shrink-0 overflow-auto">
                <Preview key={route.node} {...{ path, pipeline, graph, step }} incomplete={!!stats.missing.length} />
              </div>
            )
          )}
        </div>
      )}
      {dialog === "history" && (
        <RunHistory
          path={path}
          {...{ publication, refresh, items, navigate }}
          syncs={syncs.data ?? []}
          close={() => setDialog(null)}
        />
      )}
      {dialog === "schema" && <DatasetSchema pipeline={pipeline} close={() => setDialog(null)} />}
    </div>
  );
}
