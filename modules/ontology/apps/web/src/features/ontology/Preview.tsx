import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getBindingPreview, type PipelineDefinition, type PreviewRowRead, type RunDetailRead } from "@/api/generated";
import { getRunRowsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { Grid } from "./Grid";
import { ErrorNotice, Loading, Modal, useSource } from "./shared";
import { executable, matchGroup, sameSnapshot, sameSnapshots, type Scope } from "./mapping";
import type { GraphData } from "./api";
import type { PipelineNode } from "./graph";

export function Results({ run, fields }: { run: RunDetailRead; fields?: string[] }) {
  const rows = useQuery({
    ...getRunRowsOptions({ path: { run_id: run.id }, query: { limit: 50 } }),
    staleTime: Infinity,
  });
  if (rows.error) return <ErrorNotice error={rows.error} retry={rows.refetch} />;
  if (!rows.data) return <Loading />;
  return <Grid rows={rows.data.rows} fields={fields} label="Run results" />;
}

function RecordDetails({ record, close }: { record: PreviewRowRead; close: () => void }) {
  const pairs = Object.entries(record.source).map(([Column, Value]) => ({ Column, Value }));
  return (
    <Modal name="Sample row" info="Source values and lookup matches" close={close}>
      <div className="h-48">
        <Grid caption="Source" rows={pairs} />
      </div>
      {record.lookups.map((lookup, i) => (
        <div className="h-44" key={i}>
          <Grid
            caption={
              "Lookup " +
              (i + 1) +
              " · " +
              (lookup.match_count ?? "Unknown") +
              " matches" +
              (lookup.truncated ? " · Limited sample" : "")
            }
            rows={lookup.candidates}
          />
        </div>
      ))}
    </Modal>
  );
}

function SourcePreview({ table, run }: { table: string; run: GraphData["run"] }) {
  const source = useSource(table, true);
  if (source.error) return <ErrorNotice error={source.error} retry={source.refetch} />;
  if (!source.data) return <Loading />;
  const { fields, snapshot, preview } = source.data;
  if (!preview) return <Notice text="Source preview unavailable." />;
  const changed = run && !Object.values(run.inputs).some((input) => sameSnapshot(snapshot, input));
  return (
    <Grid
      rows={preview.rows}
      fields={Object.keys(fields)}
      label={changed ? table + " · Source snapshots differ from publication" : table}
    />
  );
}

type SampleProps = { path: Scope; input: string; graph: GraphData; pipeline: PipelineDefinition };
function MappingPreview({ graph, path, input, pipeline }: SampleProps) {
  const [inspected, setInspected] = useState<number>();
  const { sources, run } = graph;
  const sample = useQuery({
    queryKey: ["sample", path, input, sources],
    staleTime: 30000,
    queryFn: async ({ signal }) =>
      (
        await getBindingPreview({
          signal,
          body: { ...path, input, sources: executable(sources), limit: 25 },
          throwOnError: true,
        })
      ).data,
  });
  if (sample.error) return <ErrorNotice error={sample.error} retry={sample.refetch} />;
  if (!sample.data) return <Loading />;
  const { rows, inputs } = sample.data;
  const changed = run && !sameSnapshots(run.inputs, inputs);
  const source = sources[input];
  const suffix = changed ? " · Source snapshots differ from publication" : "";
  const fields = Object.keys(pipeline.inputs[input].fields);
  if (source.lookups?.length) fields.push("Lookup matches");
  const values = rows.map((row) => ({
    ...row.mapped,
    ...(row.lookups.length ? { "Lookup matches": matchGroup(row) } : {}),
  }));
  const current = inspected === undefined ? undefined : rows[inspected];
  return (
    <>
      <Grid rows={values} fields={fields} inspect={setInspected} label={"Mapped " + input + suffix} />
      {current && <RecordDetails record={current} close={() => setInspected(undefined)} />}
    </>
  );
}

type PreviewProps = {
  path: Scope;
  step: Exclude<PipelineNode["data"], { kind: "origin" }>;
  pipeline: PipelineDefinition;
  graph: GraphData;
  incomplete: boolean;
};
export function Preview({ step, graph, pipeline, path, incomplete }: PreviewProps) {
  if (step.kind === "definition")
    return graph.run ? (
      <Results run={graph.run} fields={Object.keys(pipeline.output.fields)} />
    ) : (
      <Notice text="No published output for this pipeline." />
    );
  if (step.kind === "empty") return <Notice text="This input has no source." />;
  if (step.kind === "source") return <SourcePreview table={step.table} run={graph.run} />;
  if (incomplete) return <Notice text="The mapping is incomplete." />;
  return <MappingPreview {...{ path, graph, pipeline }} input={step.input} />;
}

function Notice({ text }: { text: string }) {
  return (
    <p role="status" className="flex h-full items-center justify-center px-5 text-sm text-muted-foreground text-center">
      {text}
    </p>
  );
}
