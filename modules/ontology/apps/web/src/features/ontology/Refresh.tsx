import { useEffect } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { getRefreshDecisions } from "@/api/generated";
import type { DatasetRead, RefreshBlocker, RefreshDecision, RefreshPolicyStatus, SyncRead } from "@/api/generated";
import {
  getDatasetsQueryKey,
  getRefreshPoliciesOptions,
  getSyncsQueryKey,
} from "@/api/generated/@tanstack/react-query.gen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Navigate } from "./App";
import type { Definition } from "./catalog";
import { date, ErrorNotice, label, Loading, title } from "./shared";

export function useRefresh(pipeline: string, publication?: DatasetRead) {
  const client = useQueryClient();
  const query = useQuery({
    ...getRefreshPoliciesOptions(),
    refetchOnWindowFocus: true,
    refetchInterval: ({ state }) => {
      const status = state.data?.find((p) => p.pipeline === pipeline)?.decision.state;
      return status === "running" || status === "waiting" ? 3000 : 15000;
    },
  });
  const policy = query.data?.find((p) => p.pipeline === pipeline);
  const published = policy?.decision.published_run_id;
  useEffect(() => {
    if (published == null || published === publication?.run_id) return;
    void client.invalidateQueries({ queryKey: getDatasetsQueryKey() });
    void client.invalidateQueries({ queryKey: getSyncsQueryKey() });
  }, [client, published, publication?.run_id]);
  return { policy, error: query.error, pending: query.isPending };
}

export function readiness(policy: RefreshPolicyStatus) {
  if (!policy.enabled) return "Paused";
  if (policy.decision.blockers.some((issue) => issue.reason === "expired_input")) return "Stale input";
  return { current: "Current", ready: "Ready", waiting: "Waiting", blocked: "Blocked", running: "In progress" }[
    policy.decision.state
  ];
}

const reasons: Record<RefreshBlocker["reason"], string> = {
  static_source: "Manual input",
  uninstalled_source: "Source unavailable",
  missing_checkpoint: "No successful sync",
  sync_failed: "Last sync failed",
  runtime_unavailable: "Runtime unavailable",
  unverified_binding: "Binding has not been verified",
  stopped_refresh: "Refresh stopped",
  blocked_parent: "Blocked by",
  paused: "Refresh paused",
  expired_input: "Input exceeded its age limit",
  definition_changed: "Definition changed",
  missing_parent_policy: "Missing refresh policy",
  missing_parameter: "Needs a value for every run",
};

function changes(decision: RefreshDecision) {
  return [
    ...decision.changed_tables,
    ...decision.changed_parents,
    ...(decision.binding_changed ? ["binding"] : []),
    ...(decision.runtime_changed ? ["runtime"] : []),
  ];
}

export function age(from: string, end = Date.now()) {
  const seconds = Math.floor((end - Date.parse(from)) / 1000);
  if (seconds < 60) return Math.max(0, seconds) + "s";
  if (seconds < 3600) return Math.floor(seconds / 60) + "m";
  if (seconds < 86400) return Math.floor(seconds / 3600) + "h";
  return Math.floor(seconds / 86400) + "d";
}

export type RefreshContext = {
  publication?: DatasetRead;
  refresh: ReturnType<typeof useRefresh>;
  items: Definition[];
  syncs: SyncRead[];
  navigate: Navigate;
  selectRun: (run: number) => void;
};

export function RefreshSummary({ publication, refresh, items, syncs, navigate, selectRun }: RefreshContext) {
  const { policy, pending, error } = refresh;
  const decision = policy?.decision;
  function dependency(key: string) {
    const parent = items.find((entry) => entry.pipeline.id === key);
    const sync = syncs.find((entry) => entry.destination === key);
    if (!parent && !sync) return key;
    return (
      <Button
        size="sm"
        variant="link"
        className="h-auto p-0"
        title={key}
        onClick={() =>
          navigate(
            parent ? { pipeline: key, resource: parent.name, node: "" } : { view: "connections", sync: sync?.name },
          )
        }
      >
        {parent ? label(parent) : key}
      </Button>
    );
  }
  return (
    <section aria-label="Refresh status" className="space-y-2 border-b pb-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium">Refresh</h3>
        {error ? (
          <span role="alert">Status unavailable</span>
        ) : pending ? (
          <Loading />
        ) : !policy ? (
          <Badge variant="secondary">Manual</Badge>
        ) : (
          <>
            <Badge variant={policy.enabled && decision?.state === "blocked" ? "destructive" : "secondary"}>
              {readiness(policy)}
            </Badge>
            <span className="text-xs text-muted-foreground">
              {policy.mode === "on_change" ? "On change" : "Every " + policy.interval_seconds + "s"}
              {" · Binding #" + policy.binding_id + " · Revision " + policy.revision}
              {policy.next_due && " · Due " + date(policy.next_due)}
            </span>
          </>
        )}
      </div>
      <p>
        {publication ? (
          <>
            Serving{" "}
            <Button className="h-auto p-0" variant="link" onClick={() => selectRun(publication.run_id)}>
              run #{publication.run_id}
            </Button>
            <span className="text-muted-foreground" title={date(publication.finished_at)}>
              {" "}
              · {age(publication.finished_at)} ago
            </span>
          </>
        ) : (
          "No successful publication yet."
        )}
      </p>
      {decision && !error && (
        <>
          {decision.active_run_id && (
            <p>
              Active refresh{" "}
              <Button className="h-auto p-0" variant="link" onClick={() => selectRun(decision.active_run_id!)}>
                #{decision.active_run_id}
              </Button>
            </p>
          )}
          {decision.waiting_for.map((key) => (
            <p key={key}>Waiting for {dependency(key)} to publish.</p>
          ))}
          {decision.blockers
            .filter((issue) => issue.reason !== "paused")
            .map(({ reason, dependency: key }) => (
              <p key={reason + key}>
                {reasons[reason]} ·{" "}
                {reason === "stopped_refresh" ? (
                  <Button variant="link" className="h-auto p-0" onClick={() => selectRun(Number(key))}>
                    Run #{key}
                  </Button>
                ) : (
                  dependency(key)
                )}
              </p>
            ))}
          {changes(decision).length > 0 && (
            <p className="flex flex-wrap items-baseline gap-2">
              Changed{" "}
              {changes(decision).map((key) => (
                <span key={key}>{dependency(key)}</span>
              ))}
            </p>
          )}
        </>
      )}
    </section>
  );
}

export function DecisionHistory({ pipeline, selectRun }: { pipeline: string; selectRun: RefreshContext["selectRun"] }) {
  const decisions = useInfiniteQuery({
    queryKey: ["refresh-decisions", pipeline],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (await getRefreshDecisions({ query: { pipeline, limit: 10, cursor: pageParam }, signal, throwOnError: true }))
        .data,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    refetchInterval: (query) => (query.state.data?.pages.length === 1 ? 5000 : false),
    gcTime: 0,
  });
  if (decisions.error) return <ErrorNotice error={decisions.error} retry={decisions.refetch} />;
  if (!decisions.data) return <Loading />;
  return (
    <div className="max-h-60 overflow-auto">
      <ol className="divide-y">
        {decisions.data.pages
          .flatMap((page) => page.items)
          .map((entry) => {
            const { decision } = entry.policy;
            const details = [
              ...changes(decision),
              ...decision.waiting_for.map((id) => "Waiting for " + id),
              ...decision.blockers.map((issue) => reasons[issue.reason] + " · " + issue.dependency),
            ];
            return (
              <li className="space-y-1 py-2" key={entry.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <time dateTime={entry.recorded_at} className="text-xs text-muted-foreground">
                    {new Date(entry.recorded_at).toLocaleString()}
                  </time>
                  <span>
                    {title(entry.cause)} · {entry.slot_status ?? readiness(entry.policy)}
                  </span>
                  {entry.run_id && (
                    <Button variant="link" className="h-auto p-0" onClick={() => selectRun(entry.run_id!)}>
                      Run #{entry.run_id} · {entry.run_status}
                    </Button>
                  )}
                </div>
                <p className="text-xs text-muted-foreground">
                  Revision {entry.policy.revision} · Binding #{entry.policy.binding_id}
                  {entry.scheduled_for && " · Scheduled for " + date(entry.scheduled_for)}
                  {entry.retry_at && " · Retry after " + new Date(entry.retry_at).toLocaleTimeString()}
                  {details.length > 0 && " · " + details.join(", ")}
                </p>
              </li>
            );
          })}
      </ol>
      {decisions.hasNextPage && (
        <Button
          size="sm"
          variant="outline"
          disabled={decisions.isFetchingNextPage}
          onClick={() => decisions.fetchNextPage()}
        >
          Older decisions
        </Button>
      )}
    </div>
  );
}
