import { ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { connectorName, delivery, syncStatus, type Connection } from "./ingestion";
import { date } from "./shared";

/** What one connection offers, where each resource lands and how its latest sync went. */
export function Syncs({ connector, rows, open }: Omit<Connection, "name"> & { open: (sync: string) => void }) {
  return (
    <div className="overflow-hidden rounded-lg border">
      <Table aria-label="Syncs">
        <TableHeader className="bg-muted/50">
          <TableRow>
            <TableHead>{connector === "files" ? "Resource" : "Table"}</TableHead>
            <TableHead className="hidden md:table-cell">Raw table</TableHead>
            <TableHead className="hidden lg:table-cell">Delivery</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="hidden sm:table-cell">Latest sync</TableHead>
            <TableHead className="hidden text-right lg:table-cell">Rows</TableHead>
            <TableHead className="w-10" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(({ resource, sync }) => (
            // The name is a button without its own handler, so the row answers clicks and the keyboard alike.
            <TableRow
              key={sync ? "sync:" + sync.name : "resource:" + resource}
              className={sync ? "group h-10 cursor-pointer" : "h-10"}
              onClick={sync && (() => open(sync.name))}
            >
              <TableCell className="font-mono text-xs">
                {sync ? (
                  <button
                    type="button"
                    className="cursor-pointer rounded-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {resource}
                  </button>
                ) : (
                  resource
                )}
                {sync?.format && (
                  <span className="ml-2 font-sans text-muted-foreground">
                    {connectorName(connector, sync.format)}
                  </span>
                )}
              </TableCell>
              <TableCell className="hidden md:table-cell">{sync?.destination ?? "—"}</TableCell>
              <TableCell className="hidden lg:table-cell">
                {sync ? (sync.extraction_group ?? delivery(sync)) : "—"}
              </TableCell>
              <TableCell>
                <Badge variant={sync?.latest_run?.status === "failed" ? "destructive" : "secondary"}>
                  {syncStatus(sync)}
                </Badge>
              </TableCell>
              <TableCell className="hidden tabular-nums sm:table-cell">
                {sync?.latest_run ? date(sync.latest_run.finished_at ?? sync.latest_run.created_at) : "—"}
              </TableCell>
              <TableCell className="hidden text-right tabular-nums lg:table-cell">
                {sync?.latest_run?.row_count?.toLocaleString() ?? "—"}
              </TableCell>
              <TableCell>
                {sync && (
                  <ChevronRight className="ml-auto size-4 text-muted-foreground group-hover:text-foreground" />
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
