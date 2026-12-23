import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getBindingPreview, type PipelineDefinition, type PreviewRowRead, type RunDetailRead, type StepRead } from "@/api/generated";
import { getRunRowsOptions, getStepRowsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { Grid } from "./Grid";
import { ErrorNotice, Loading, Modal, title, useSource } from "./shared";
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
  return <Grid rows={rows.data.rows} fields={fields} truncated={rows.data.truncated} label="Run results" />;
}

function StepRows({ run, step, fields }: { run: RunDetailRead; step: string; fields?: string[] }) {
  const rows = useQuery({
    ...getStepRowsOptions({ path: { run_id: run.id, step } }),
    staleTime: Infinity,
    // A size or time limit gives the same answer again.
    retry: false,
  });
  if (rows.error) return <ErrorNotice error={rows.error} retry={rows.refetch} />;
  if (!rows.data) return <Loading />;
  return <Grid rows={rows.data.rows} fields={fields} truncated={rows.data.truncated} label={title(step) + " rows"} />;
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
      truncated={preview.truncated}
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
  selection: PipelineNode["data"];
  step: string;
  steps: Record<string, StepRead>;
  pipeline: PipelineDefinition;
  graph: GraphData;
  incomplete: boolean;
};
export function Preview({ selection, step, steps, graph, pipeline, path, incomplete }: PreviewProps) {
  if (selection.kind === "definition" || selection.kind === "query")
    return graph.run ? (
      <Results run={graph.run} fields={Object.keys(pipeline.output.fields)} />
    ) : (
      <Notice text="No published output for this pipeline." />
    );
  if (selection.kind === "step")
    return graph.run ? (
      <StepRows run={graph.run} step={step} fields={steps[step] && Object.keys(steps[step].fields)} />
    ) : (
      <Notice text="Publish this pipeline to preview its steps." />
    );
  if (selection.kind === "empty") return <Notice text="This input has no source." />;
  if (selection.kind === "source") return <SourcePreview table={selection.table} run={graph.run} />;
  if (incomplete) return <Notice text="The mapping is incomplete." />;
  return <MappingPreview {...{ path, graph, pipeline }} input={selection.input} />;
}

function Notice({ text }: { text: string }) {
  return (
    <p role="status" className="flex h-full items-center justify-center px-5 text-sm text-muted-foreground text-center">
      {text}
    </p>
  );
}
