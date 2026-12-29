import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, FileSpreadsheet } from "lucide-react";
import type { ConnectionRead, SnapshotRead, SyncRead } from "@/api/generated";
import { getSourceQueryKey, getSyncsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { matches } from "./catalog";
import { sameSnapshot } from "./mapping";
import { title } from "./shared";

export function connectionName(name: string) {
  return title(name).replace(/\berp\b/gi, "ERP");
}

const connectors: Record<string, string> = {
  postgresql: "PostgreSQL",
  mssql: "SQL Server",
  mysql: "MySQL",
  sqlite: "SQLite",
  files: "Files",
};
export function connectorName(connector: string, format?: SyncRead["format"]) {
  if (format) return format === "parquet" ? "Parquet" : format.toUpperCase();
  return connectors[connector] ?? title(connector);
}

/** How a sync adds rows to its table. */
export function delivery(sync: SyncRead) {
  if (sync.mode === "incremental") return "Incremental";
  return sync.mode === "append" ? "New rows only" : "Full replacement";
}

/** Where a sync stands. A resource without one has never been registered. */
export function syncStatus(sync?: SyncRead) {
  if (!sync) return "No sync";
  if (!sync.installed) return "Unavailable";
  if (sync.latest_run) return title(sync.latest_run.status);
  return sync.format ? "Awaiting upload" : "Never synced";
}

export function SourceIcon({ connector }: { connector: string }) {
  const Icon = connector === "files" ? FileSpreadsheet : Database;
  return <Icon className="size-4 shrink-0 text-muted-foreground" />;
}

function active(sync: SyncRead) {
  return sync.latest_run?.status === "queued" || sync.latest_run?.status === "running";
}

export function useSyncs() {
  const client = useQueryClient();
  const query = useQuery({
    ...getSyncsOptions(),
    // An FDE may have submitted a refresh while the viewer was in another tab.
    refetchOnWindowFocus: true,
    refetchInterval: ({ state }) => (state.data?.some(active) ? 1500 : false),
  });
  const previous = useRef(query.data);
  useEffect(() => {
    if (!query.data) return;
    const byDestination = new Map(previous.current?.map((s) => [s.destination, s.checkpoint]));
    previous.current = query.data;
    for (const sync of query.data) {
      const old = byDestination.get(sync.destination);
      if (!old || !sync.checkpoint || sameSnapshot(old, sync.checkpoint)) continue;
      void client.invalidateQueries({ queryKey: getSourceQueryKey({ path: { table: sync.destination } }) });
      void client.invalidateQueries({ queryKey: ["sample"] });
    }
  }, [client, query.data]);
  return query;
}

// A newer checkpoint from the same table still represents the same origin.
// A reused name with a different Iceberg UUID must never imply lineage.
export function originsFor(syncs: SyncRead[], inputs?: Record<string, SnapshotRead>) {
  const origins = new Map<string, SyncRead>();
  for (const sync of syncs) {
    if (!sync.installed || !sync.checkpoint) continue;
    if (inputs && inputs[sync.destination]?.uuid !== sync.checkpoint.uuid) continue;
    origins.set(sync.destination, sync);
  }
  return origins;
}

type Entry = Pick<SyncRead, "connection" | "connector" | "resource"> & { sync?: SyncRead };
export type Connection = { name: string; connector: string; rows: Entry[] };

export function inventory(connections: ConnectionRead[], syncs: SyncRead[]) {
  const rows: Entry[] = syncs.map((sync) => ({
    connection: sync.connection,
    resource: sync.resource,
    connector: sync.connector,
    sync,
  }));
  const registered = new Set(syncs.filter((s) => s.installed).map((s) => s.connection + "." + s.resource));
  for (const { name: connection, connector, resources } of connections) {
    for (const resource of resources) {
      if (!registered.has(connection + "." + resource)) rows.push({ connection, resource, connector });
    }
  }
  return rows.sort((a, b) => a.connection.localeCompare(b.connection) || a.resource.localeCompare(b.resource));
}

/** Each connected system once, with every resource it offers and the syncs that read them. */
export function connectionList(connections: ConnectionRead[], syncs: SyncRead[]): Connection[] {
  const rows = inventory(connections, syncs);
  // A connection that was removed still owns the syncs that used it.
  const connectors = new Map(rows.map((row) => [row.connection, row.connector]));
  for (const { name, connector } of connections) connectors.set(name, connector);
  return [...connectors]
    .map(([name, connector]) => ({ name, connector, rows: rows.filter((row) => row.connection === name) }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** The most recent time that any of these syncs ran. */
export function lastRun(rows: Entry[]) {
  const runs = rows.flatMap(({ sync }) => sync?.latest_run ?? []);
  const times = runs.map((run) => run.finished_at ?? run.created_at);
  return times.sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1);
}

export function matchesEntry(search: string, { connection, connector, resource, sync }: Entry) {
  return matches(
    search,
    connection,
    connector,
    connectorName(connector, sync?.format),
    resource,
    sync?.destination,
    sync?.latest_run?.file_name,
  );
}
