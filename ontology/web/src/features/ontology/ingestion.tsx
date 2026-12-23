import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, FileSpreadsheet } from "lucide-react";
import type { ConnectionRead, SnapshotRead, SyncRead } from "@/api/generated";
import { getSourceQueryKey, getSyncsOptions } from "@/api/generated/@tanstack/react-query.gen";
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

export function SourceIcon({ connector }: { connector: string }) {
  return connector === "files" ? (
    <FileSpreadsheet className="text-emerald-600" />
  ) : (
    <Database className="text-amber-600" />
  );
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

export function inventory(connections: ConnectionRead[], syncs: SyncRead[]) {
  type Entry = Pick<SyncRead, "connection" | "connector" | "resource"> & { sync?: SyncRead };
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
