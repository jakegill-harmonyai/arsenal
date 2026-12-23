import { useInfiniteQuery } from "@tanstack/react-query";
import {
  getSyncRuns,
  type DatasetRead,
  type RefreshPolicyStatus,
  type SnapshotRead,
  type SyncRead,
} from "@/api/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { connectionName, connectorName, SourceIcon } from "./ingestion";
import { age } from "./Refresh";
import { sameSnapshot } from "./mapping";
import { ErrorNotice, Loading, title } from "./shared";

type Details = { sync: SyncRead; published?: SnapshotRead; publication?: DatasetRead; policy?: RefreshPolicyStatus };

function History({ sync, published, publication }: Details) {
  const limit = 20;
  const history = useInfiniteQuery({
    queryKey: ["sync-history", sync.name, sync.latest_run?.id, sync.latest_run?.status],
    initialPageParam: undefined as number | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (await getSyncRuns({ query: { sync: sync.name, limit, before: pageParam }, signal, throwOnError: true })).data,
    getNextPageParam: (runs) => (runs.length === limit ? runs.at(-1)?.id : undefined),
  });
  if (history.error) return <ErrorNotice error={history.error} retry={history.refetch} />;
  if (!history.data) return <Loading />;
  const runs = history.data.pages.flat();
  return (
    <section className="space-y-3 border-t pt-5">
      <h3 className="font-medium">{sync.mode === "incremental" ? "Delivery history" : sync.format ? "Upload history" : "Sync history"}</h3>
      {!runs.length && (
        <p className="text-muted-foreground">{sync.format ? "No files uploaded yet." : "No syncs yet."}</p>
      )}
      <ol className="divide-y">
        {runs.map((run) => (
          <li key={run.id} className="space-y-1.5 py-3 first:pt-0">
            <div className="flex items-start justify-between gap-2">
              <span className="min-w-0 break-all font-medium">
                {run.file_name ?? (run.batch ? "Batch #" : run.file_sha256 ? "Upload #" : "Sync #") + run.id}
              </span>
              <Badge variant={run.status === "failed" ? "destructive" : "secondary"}>{title(run.status)}</Badge>
            </div>
            <p className="text-xs text-muted-foreground">
              {new Date(run.finished_at ?? run.created_at).toLocaleString()}
              {run.row_count != null &&
                " · " + run.row_count.toLocaleString() + (run.row_count === 1 ? " row" : " rows")}
              {run.file_size != null && " · " + run.file_size.toLocaleString() + " bytes"}
            </p>
            {run.batch && (
              <p className="text-xs text-muted-foreground">
                Position {run.batch.after} → {run.batch.through}
                {run.batch.applied != null && ` · ${run.batch.applied} of ${run.batch.events} changes applied`}
              </p>
            )}
            {run.error && <p className="text-destructive">{run.error}</p>}
            {run.output && (
              <div className="flex flex-wrap gap-1">
                {sameSnapshot(run.output, sync.checkpoint ?? undefined) && (
                  <Badge variant="outline">Current raw table</Badge>
                )}
                {sameSnapshot(run.output, published) && (
                  <>
                    <Badge variant="outline">Used by this publication</Badge>
                    {run.finished_at &&
                      publication &&
                      Date.parse(publication.finished_at) >= Date.parse(run.finished_at) && (
                        <span className="text-xs text-muted-foreground">
                          Published {age(run.finished_at, Date.parse(publication.finished_at))} after sync
                        </span>
                      )}
                  </>
                )}
              </div>
            )}
            {(run.file_sha256 || run.output) && (
              <details className="text-xs text-muted-foreground">
                <summary className="cursor-pointer">Run details</summary>
                {run.batch && <p className="mt-2 break-all">Extraction {run.batch.extraction_id}</p>}
                {run.batch && <p className="break-all">Batch {run.request_id}</p>}
                {run.output && <p className="mt-2">Snapshot {run.output.snapshot_id}</p>}
                {run.file_sha256 && <p className="mt-2 break-all">SHA-256 {run.file_sha256}</p>}
              </details>
            )}
          </li>
        ))}
      </ol>
      {history.hasNextPage && (
        <Button variant="outline" disabled={history.isFetchingNextPage} onClick={() => history.fetchNextPage()}>
          Load older runs
        </Button>
      )}
    </section>
  );
}

export function SourceDetails({ sync, published, publication, policy, close }: Details & { close: () => void }) {
  const batch = sync.latest_run?.batch;
  const refresh = sync.format
    ? "On upload"
    : sync.interval_seconds
      ? "Every " + sync.interval_seconds + " seconds"
      : "On demand";
  const limit = policy?.max_input_age_seconds?.[sync.destination];
  const expired = policy?.decision.blockers.some(
    (issue) => issue.reason === "expired_input" && issue.dependency === sync.destination,
  );
  const rows = [
    ["Connection", sync.connection],
    ["Resource", sync.resource],
    ...(sync.sheet ? [["Worksheet", sync.sheet]] : []),
    ["Raw table", sync.destination],
    ["Delivery", sync.mode === "incremental" ? "Incremental" : "Full replacement"],
    ...(batch
      ? [["Committed position", sync.latest_run?.status === "succeeded" ? batch.through : batch.after]]
      : sync.extraction_group
        ? [["Extraction group", sync.extraction_group]]
        : [["Raw sync", refresh]]),
    ...(sync.last_success_at
      ? [["Last success", age(sync.last_success_at) + " ago · " + new Date(sync.last_success_at).toLocaleString()]]
      : []),
    ...(limit ? [["Input age limit", limit + "s"]] : []),
    ...(sync.next_due ? [["Next sync", new Date(sync.next_due).toLocaleString()]] : []),
  ];
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent className="top-0 right-0 left-auto flex h-dvh max-h-dvh w-full max-w-full translate-x-0 translate-y-0 flex-col gap-6 overflow-y-auto rounded-none p-6 sm:max-w-md">
        <DialogHeader className="pr-6">
          <DialogTitle className="flex items-center gap-2 break-all">
            <SourceIcon connector={sync.connector} />
            {title(sync.resource)}
          </DialogTitle>
          <DialogDescription>
            {connectionName(sync.connection)} · {connectorName(sync.connector, sync.format)}
          </DialogDescription>
        </DialogHeader>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
          {rows.map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-muted-foreground">{name}</dt>
              <dd className="break-all">{value}</dd>
            </div>
          ))}
        </dl>
        {expired && (
          <p role="status" className="text-destructive">
            This input is too old for a new publication.
          </p>
        )}
        {!sync.installed && <p role="status">The installed resource has changed. This sync is unavailable.</p>}
        {published && sync.checkpoint && !sameSnapshot(sync.checkpoint, published) && (
          <p role="status">This publication uses an earlier snapshot of the raw table.</p>
        )}
        <History sync={sync} published={published} publication={publication} />
      </DialogContent>
    </Dialog>
  );
}
