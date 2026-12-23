import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronRight, Search } from "lucide-react";
import type { SyncRead } from "@/api/generated";
import { getConnectionsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { ViewProps } from "./Definitions";
import { matches } from "./catalog";
import { connectionName, connectorName, inventory, SourceIcon, useSyncs } from "./ingestion";
import { ErrorNotice, Loading, title } from "./shared";
import { SourceDetails } from "./SourceDetails";

function status(sync?: SyncRead) {
  if (!sync) return "No sync";
  if (!sync.installed) return "Unavailable";
  if (sync.latest_run) return title(sync.latest_run.status);
  return sync.format ? "Awaiting upload" : "Never synced";
}

export default function Connections({ items, route, navigate }: ViewProps) {
  const [search, setSearch] = useState("");
  const connections = useQuery(getConnectionsOptions());
  const syncs = useSyncs();
  const selected = syncs.data?.find((s) => s.name === route.sync);
  const rows = inventory(connections.data ?? [], syncs.data ?? []).filter(({ connection, connector, resource, sync }) =>
    matches(
      search,
      connection,
      connector,
      connectorName(connector, sync?.format),
      resource,
      sync?.destination,
      sync?.latest_run?.file_name,
    ),
  );
  const failed = [connections, syncs].find((q) => q.error);
  return (
    <section className="mx-auto w-full min-w-0 max-w-6xl space-y-6 p-5 lg:p-8">
      <header className="flex flex-wrap items-center gap-3">
        {items.length > 0 && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Back to lineage"
            onClick={() => navigate({ view: "pipelines" })}
          >
            <ArrowLeft />
          </Button>
        )}
        <h1 className="text-2xl font-semibold tracking-tight">Connections</h1>
        <div className="relative ml-auto w-full sm:max-w-80">
          <Search className="absolute left-2.5 top-2 size-4 text-muted-foreground" />
          <Input
            type="search"
            aria-label="Search connections"
            placeholder="Search connections, resources or tables…"
            className="pl-8"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
      </header>
      {failed ? (
        <ErrorNotice error={failed.error} retry={failed.refetch} />
      ) : !connections.data || !syncs.data ? (
        <Loading />
      ) : !rows.length ? (
        <p role="status" className="py-8 text-muted-foreground">
          {search ? "No matching resources." : "No source resources are configured."}
        </p>
      ) : (
        <div className="overflow-hidden rounded-lg border">
          <Table aria-label="Source resources">
            <TableHeader className="bg-muted/50">
              <TableRow>
                <TableHead>Connection</TableHead>
                <TableHead>Resource</TableHead>
                <TableHead className="hidden md:table-cell">Raw table</TableHead>
                <TableHead className="hidden lg:table-cell">Delivery</TableHead>
                <TableHead>Latest sync</TableHead>
                <TableHead className="hidden text-right lg:table-cell">Rows</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map(({ connection, connector, resource, sync }) => (
                <TableRow key={sync ? sync.name : connection + "." + resource}>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <SourceIcon connector={connector} />
                      <div>
                        {connectionName(connection)}
                        <div className="text-xs text-muted-foreground">{connectorName(connector, sync?.format)}</div>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell>
                    {sync ? (
                      <Button
                        variant="link"
                        className="px-0"
                        onClick={() => navigate({ view: "connections", sync: sync.name })}
                      >
                        {title(resource)} <ChevronRight className="text-muted-foreground" />
                      </Button>
                    ) : (
                      title(resource)
                    )}
                  </TableCell>
                  <TableCell className="hidden md:table-cell">{sync?.destination ?? "—"}</TableCell>
                  <TableCell className="hidden lg:table-cell">
                    {!sync ? "—" : sync.mode === "incremental" ? "Incremental" : sync.extraction_group ?? "Full replacement"}
                  </TableCell>
                  <TableCell>
                    <Badge variant={sync?.latest_run?.status === "failed" ? "destructive" : "secondary"}>
                      {status(sync)}
                    </Badge>
                    {sync?.latest_run && (
                      <div className="mt-1 text-xs text-muted-foreground">
                        {new Date(sync.latest_run.finished_at ?? sync.latest_run.created_at).toLocaleString()}
                      </div>
                    )}
                  </TableCell>
                  <TableCell className="hidden text-right tabular-nums lg:table-cell">
                    {sync?.latest_run?.row_count?.toLocaleString() ?? "—"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {selected && <SourceDetails key={selected.name} sync={selected} close={() => navigate({ sync: "" })} />}
      {route.sync && syncs.data && !selected && <p role="status">This sync is unavailable.</p>}
    </section>
  );
}
