import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import type { RunDetailRead, RunRead } from "@/api/generated";
import { getRunOptions, getRunsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { date, ErrorNotice, Loading, Modal, Picker, Snapshots, title } from "./shared";
import type { Scope } from "./mapping";
import { DecisionHistory, RefreshSummary, type RefreshContext } from "./Refresh";
import { Results } from "./Preview";

export function running(run?: RunRead) {
  return run?.status === "queued" || run?.status === "running";
}

function Parameters({ values = {} }: { values: RunDetailRead["parameters"] }) {
  const parameters = Object.entries(values);
  if (!parameters.length) return null;
  return <p className="text-xs">{parameters.map(([name, value]) => title(name) + " " + value).join(" · ")}</p>;
}

type HistoryProps = Omit<RefreshContext, "selectRun"> & { path: Scope; close: () => void };
export function RunHistory({ path, close, ...context }: HistoryProps) {
  const [selected, setSelected] = useState<number>();
  const [showDecisions, setShowDecisions] = useState(false);
  const selectRun = (id: number) => {
    setSelected(id);
    setShowDecisions(false);
  };
  const list = useQuery({
    ...getRunsOptions({ query: { ...path, limit: 25 } }),
    gcTime: 0,
    refetchInterval: (q) => (q.state.data?.items.some(running) ? 1500 : 5000),
  });
  const runId = selected ?? list.data?.items[0]?.id;
  const { data: run, error } = useQuery({
    ...getRunOptions({ path: { run_id: runId ?? 0 } }),
    enabled: !!runId,
    refetchInterval: (q) => (running(q.state.data) ? 1200 : false),
  });
  const choices = list.data?.items ?? [];
  const runs = run && !choices.some((item) => item.id === run.id) ? [run, ...choices] : choices;
  return (
    <Modal name="Run history" info={path.pipeline} close={close}>
      <RefreshSummary
        {...context}
        selectRun={selectRun}
        navigate={(changes) => {
          close();
          context.navigate(changes);
        }}
      />
      {context.refresh.policy && (
        <details open={showDecisions} onToggle={(event) => setShowDecisions(event.currentTarget.open)}>
          <summary className="cursor-pointer font-medium">Refresh decisions</summary>
          {showDecisions && <DecisionHistory pipeline={path.pipeline} selectRun={selectRun} />}
        </details>
      )}
      {list.error ? (
        <ErrorNotice error={list.error} retry={list.refetch} />
      ) : !list.data ? (
        <Loading />
      ) : !runs.length && !runId ? (
        <p>No runs yet.</p>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <Picker
              label="Run"
              choices={runs.map((item) => ({
                value: String(item.id),
                label: "#" + item.id + " · " + title(item.kind) + " · " + item.status,
                description: date(item.created_at),
              }))}
              value={String(runId)}
              onChange={(v) => setSelected(Number(v))}
            />
            <Button variant="outline" aria-label="Refresh runs" size="icon" onClick={() => list.refetch()}>
              <RefreshCw />
            </Button>
          </div>
          {error ? (
            <ErrorNotice error={error} />
          ) : run ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="secondary">{title(run.status)}</Badge>
                {run.id === context.publication?.run_id && <Badge>Current publication</Badge>}
                <span className="text-muted-foreground text-xs">
                  Attempt {run.attempt} · Binding #{run.binding_id} · {run.runtime} · {run.engine} {run.engine_version}{" "}
                  · {date(run.created_at)}
                </span>
              </div>
              <Parameters values={run.parameters} />
              {run.error && <ErrorNotice error={run.error} />}
              {run.retry_at ? (
                <p>Retry after {new Date(run.retry_at).toLocaleString()}</p>
              ) : (
                running(run) && <p>Checking the worker for updates…</p>
              )}
              {run.kind === "validation" && <p>Validation only. Published data stays unchanged.</p>}
              {run.status === "succeeded" ? (
                <div className="h-72">
                  <Results run={run} />
                </div>
              ) : (
                <Snapshots inputs={run.inputs} />
              )}
            </>
          ) : (
            <Loading />
          )}
        </>
      )}
    </Modal>
  );
}
