import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronRight, Search } from "lucide-react";
import { getConnectionsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { ViewProps } from "./Definitions";
import { matches } from "./catalog";
import {
  connectionList,
  connectionName,
  connectorName,
  lastRun,
  matchesEntry,
  SourceIcon,
  syncStatus,
  useSyncs,
  type Connection,
} from "./ingestion";
import { date, ErrorNotice, Loading } from "./shared";
import { SourceDetails } from "./SourceDetails";
import { Syncs } from "./Syncs";

/** One label when every sync agrees. Otherwise each label with its count, failures first. */
function Statuses({ rows }: Pick<Connection, "rows">) {
  const groups = new Map<string, { count: number; failed: boolean }>();
  for (const { sync } of rows) {
    const group = groups.get(syncStatus(sync)) ?? { count: 0, failed: false };
    const failed = group.failed || sync?.latest_run?.status === "failed";
    groups.set(syncStatus(sync), { count: group.count + 1, failed });
  }
  return (
    <div className="flex flex-wrap gap-1">
      {[...groups]
        .sort(([, a], [, b]) => Number(b.failed) - Number(a.failed))
        .map(([name, { count, failed }]) => (
          <Badge key={name} variant={failed ? "destructive" : "secondary"}>
            {groups.size > 1 ? name + " " + count : name}
          </Badge>
        ))}
    </div>
  );
}

function ConnectionTable({ connections, open }: { connections: Connection[]; open: (name: string) => void }) {
  return (
    <div className="overflow-hidden rounded-lg border">
      <Table aria-label="Connections">
        <TableHeader className="bg-muted/50">
          <TableRow>
            <TableHead>Connection</TableHead>
            <TableHead className="hidden sm:table-cell">Type</TableHead>
            <TableHead className="hidden sm:table-cell">Contains</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="hidden md:table-cell">Latest sync</TableHead>
            <TableHead className="w-10" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {connections.map(({ name, connector, rows }) => {
            const count = new Set(rows.map((row) => row.resource)).size;
            const last = lastRun(rows);
            return (
              // The name is a button without its own handler, so the row answers clicks and the keyboard alike.
              <TableRow key={name} className="group h-12 cursor-pointer" onClick={() => open(name)}>
                <TableCell>
                  <div className="flex items-center gap-2">
                    <SourceIcon connector={connector} />
                    <button
                      type="button"
                      className="cursor-pointer rounded-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {connectionName(name)}
                    </button>
                  </div>
                </TableCell>
                <TableCell className="hidden sm:table-cell">{connectorName(connector)}</TableCell>
                <TableCell className="hidden sm:table-cell">
                  {count.toLocaleString() + (connector === "files" ? " resource" : " table") + (count === 1 ? "" : "s")}
                </TableCell>
                <TableCell>{rows.length ? <Statuses rows={rows} /> : "—"}</TableCell>
                <TableCell className="hidden tabular-nums md:table-cell">{last ? date(last) : "—"}</TableCell>
                <TableCell>
                  <ChevronRight className="ml-auto size-4 text-muted-foreground group-hover:text-foreground" />
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

export default function Connections({ items, route, navigate }: ViewProps) {
  const [search, setSearch] = useState("");
  const connections = useQuery(getConnectionsOptions());
  const syncs = useSyncs();
  const selected = syncs.data?.find((s) => s.name === route.sync);
  const all = connectionList(connections.data ?? [], syncs.data ?? []);
  // A link from a pipeline names only the sync, so its connection is looked up here.
  const name = selected?.connection ?? route.connection;
  const current = all.find((c) => c.name === name);
  const rows = current?.rows.filter((row) => matchesEntry(search, row)) ?? [];
  const found = all.filter(
    ({ name, connector, rows }) =>
      matches(search, name, connector, connectorName(connector)) || rows.some((row) => matchesEntry(search, row)),
  );
  const open = (connection: string, sync = "") => navigate({ view: "connections", connection, sync });

  function content() {
    const failed = [connections, syncs].find((q) => q.error);
    if (failed) return <ErrorNotice error={failed.error} retry={failed.refetch} />;
    if (!connections.data || !syncs.data) return <Loading />;
    if (current && rows.length)
      return <Syncs connector={current.connector} rows={rows} open={(sync) => open(current.name, sync)} />;
    if (!current && found.length) return <ConnectionTable connections={found} open={open} />;
    const empty = current
      ? search
        ? "No matching resources."
        : "No source resources are configured."
      : search
        ? "No matching connections."
        : "No connections are configured.";
    return (
      <p role="status" className="py-8 text-muted-foreground">
        {empty}
      </p>
    );
  }
  return (
    <section className="mx-auto w-full min-w-0 max-w-6xl space-y-6 p-5 lg:p-8">
      <header className="flex flex-wrap items-center gap-3">
        {(current || items.length > 0) && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={current ? "Back to connections" : "Back to lineage"}
            onClick={() => (current ? open("") : navigate({ view: "pipelines" }))}
          >
            <ArrowLeft />
          </Button>
        )}
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            {current ? connectionName(current.name) : "Connections"}
          </h1>
          {current && (
            <p className="flex items-center gap-1.5 text-muted-foreground">
              <SourceIcon connector={current.connector} />
              {connectorName(current.connector)}
            </p>
          )}
        </div>
        <div className="relative ml-auto w-full sm:max-w-80">
          <Search className="absolute left-2.5 top-2 size-4 text-muted-foreground" />
          <Input
            type="search"
            aria-label={current ? "Search syncs" : "Search connections"}
            placeholder={current ? "Search syncs" : "Search connections, resources or tables…"}
            className="pl-8"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
      </header>
      {current && <h2 className="font-medium">Syncs</h2>}
      {content()}
      {selected && <SourceDetails key={selected.name} sync={selected} close={() => open(selected.connection)} />}
      {route.connection && connections.data && syncs.data && !current && (
        <p role="status">This connection is unavailable.</p>
      )}
      {route.sync && syncs.data && !selected && <p role="status">This sync is unavailable.</p>}
    </section>
  );
}
