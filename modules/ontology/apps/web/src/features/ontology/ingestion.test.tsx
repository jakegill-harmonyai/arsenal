import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { SyncRead } from "@/api/generated";
import { getConnectionsOptions, getSyncsOptions } from "@/api/generated/@tanstack/react-query.gen";
import { inventory, originsFor } from "./ingestion";
import { SourceDetails } from "./SourceDetails";
import Connections from "./Connections";

const completed = {
  status: "succeeded" as const,
  attempt: 1,
  error: null,
  file_name: null,
  file_size: null,
  file_sha256: null,
  started_at: null,
  finished_at: null,
  row_count: null,
};
const checkpoint = { table: "raw.cells", uuid: "cells-uuid", snapshot_id: "2" };
const sync: SyncRead = {
  name: "copy_cells",
  connector: "postgresql",
  connection: "plant",
  resource: "cells",
  destination: checkpoint.table,
  installed: true,
  next_due: null,
  checkpoint,
  format: null,
  sheet: null,
  latest_run: null,
};
const file: SyncRead = {
  ...sync,
  name: "import_orders",
  connector: "files",
  connection: "uploads",
  resource: "orders",
  destination: "raw.orders",
  checkpoint: null,
  format: "csv",
};
const connection = { name: "uploads", connector: "files", resources: ["orders", "shifts"] };

test("lineage checks table identity while allowing an earlier publication", () => {
  const withSnapshot = (uuid: string) => originsFor([sync], { "raw.cells": { ...checkpoint, uuid, snapshot_id: "1" } });
  expect(withSnapshot("cells-uuid").get("raw.cells")).toBe(sync);
  expect(withSnapshot("replaced").size).toBe(0);
  expect(originsFor([{ ...sync, installed: false }]).size).toBe(0);
  expect(originsFor([file]).size).toBe(0);
});

test("connections retain unregistered resources, pending uploads and multiple destinations", () => {
  const second = { ...file, name: "second", destination: "raw.other" };
  const rows = inventory([connection], [file, second]);
  expect(rows.map((r) => r.sync?.name)).toEqual([file.name, "second", undefined]);
  expect(rows.at(-1)?.resource).toBe("shifts");
});

test("Connections shows a pending file resource without offering an upload", () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(getSyncsOptions().queryKey, [file]);
  client.setQueryData(getConnectionsOptions().queryKey, [connection]);
  client.setQueryData(["sync-history", file.name, undefined, undefined], { pages: [[]], pageParams: [undefined] });
  render(
    <QueryClientProvider client={client}>
      <Connections
        items={[]}
        route={{
          view: "connections",
          sync: file.name,
          section: "Discover",
          node: "",
          resource: "",
          dataset: "",
          pipeline: "",
        }}
        navigate={() => {}}
      />
    </QueryClientProvider>,
  );
  expect(screen.getByText("Awaiting upload")).toBeTruthy();
  const panel = within(screen.getByRole("dialog"));
  expect(panel.getByText("No files uploaded yet.")).toBeTruthy();
  expect(document.querySelector('input[type="file"]')).toBeNull();
  expect(panel.queryByRole("button", { name: /upload|replace/i })).toBeNull();
});

test("a delivered file keeps its history and provenance without replacement controls", () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const output = { ...checkpoint, table: file.destination };
  const run = {
    id: 3,
    status: "succeeded",
    file_name: "orders.csv",
    row_count: 16,
    output,
    created_at: "2026-01-01T00:00:00Z",
  };
  client.setQueryData(["sync-history", file.name, undefined, undefined], { pages: [[run]], pageParams: [undefined] });
  render(
    <QueryClientProvider client={client}>
      <SourceDetails sync={{ ...file, checkpoint: output }} published={output} close={() => {}} />
    </QueryClientProvider>,
  );
  const panel = within(screen.getByRole("dialog"));
  expect(panel.getByText("orders.csv")).toBeTruthy();
  expect(panel.getByText("Used by this publication")).toBeTruthy();
  expect(panel.getByText("Current raw table")).toBeTruthy();
  expect(document.querySelector('input[type="file"]')).toBeNull();
  expect(panel.queryByRole("button", { name: /upload|replace/i })).toBeNull();
});

test("the source inspector distinguishes the pinned sync from the latest and keeps SQL read-only", () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const published = { ...checkpoint, snapshot_id: "1" };
  const runs = [checkpoint, published].map((output, index) => ({
    id: 2 - index,
    status: "succeeded",
    output,
    created_at: "2026-01-01T00:00:00Z",
  }));
  client.setQueryData(["sync-history", sync.name, undefined, undefined], { pages: [runs], pageParams: [undefined] });
  render(
    <QueryClientProvider client={client}>
      <SourceDetails sync={sync} published={published} close={() => {}} />
    </QueryClientProvider>,
  );
  const [latest, pinned] = screen.getAllByRole("listitem");
  expect(within(latest).getByText("Current raw table")).toBeTruthy();
  expect(within(latest).queryByText("Used by this publication")).toBeNull();
  expect(within(pinned).getByText("Used by this publication")).toBeTruthy();
  expect(screen.queryByLabelText("Select file")).toBeNull();
});

test("a failed change batch keeps the previous position visible", () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const run = {
    id: 8, sync: sync.name, request_id: "batch", attempt: 1, status: "failed" as const,
    file_sha256: "abc", file_name: null, file_size: 42, output: null, row_count: null, error: "Invalid key",
    created_at: "2026-01-01T00:00:00Z", started_at: null, finished_at: null,
    batch: { extraction_id: "export", after: "71", through: "76", events: 5, applied: null },
  };
  client.setQueryData(["sync-history", sync.name, run.id, run.status], { pages: [[run]], pageParams: [undefined] });
  render(
    <QueryClientProvider client={client}>
      <SourceDetails sync={{ ...sync, mode: "incremental", latest_run: run }} close={() => {}} />
    </QueryClientProvider>,
  );
  const panel = within(screen.getByRole("dialog"));
  expect(panel.getByText("71")).toBeTruthy();
  expect(panel.getByText("Position 71 → 76")).toBeTruthy();
  expect(panel.getByText("Batch #8")).toBeTruthy();
  expect(panel.getByText("Invalid key")).toBeTruthy();
});

const route = {
  view: "connections" as const,
  section: "Discover" as const,
  node: "",
  resource: "",
  dataset: "",
  pipeline: "",
};
const run = {
  id: 1,
  ...completed,
  sync: sync.name,
  request_id: "run",
  output: null,
  created_at: "2026-01-01T00:00:00Z",
};
const plant = { name: "plant", connector: "postgresql", resources: ["cells", "lines"] };

function openConnections(changes: { connection?: string; sync?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const lines = { ...sync, name: "copy_lines", resource: "lines", destination: "raw.lines" };
  client.setQueryData(getSyncsOptions().queryKey, [
    { ...sync, latest_run: { ...run, status: "failed" as const } },
    { ...lines, latest_run: { ...run, id: 2, sync: lines.name } },
    file,
  ]);
  client.setQueryData(getConnectionsOptions().queryKey, [plant, connection, { name: "empty", connector: "mssql", resources: [] }]);
  client.setQueryData(["sync-history", file.name, undefined, undefined], { pages: [[]], pageParams: [undefined] });
  const navigate = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <Connections items={[]} route={{ ...route, ...changes }} navigate={navigate} />
    </QueryClientProvider>,
  );
  return navigate;
}

test("each connected system is listed once with its tables and failures", () => {
  const navigate = openConnections();
  const [, empty, database, uploads] = screen.getAllByRole("row");
  expect(screen.getAllByRole("row")).toHaveLength(4);
  expect(within(empty).getByText("0 tables")).toBeTruthy();
  expect(within(database).getByText("2 tables")).toBeTruthy();
  expect(within(database).getByText("Failed 1")).toBeTruthy();
  expect(within(database).getByText("Succeeded 1")).toBeTruthy();
  expect(within(uploads).getByText("2 resources")).toBeTruthy();
  fireEvent.click(within(database).getByText("2 tables"));
  expect(navigate).toHaveBeenCalledWith({ view: "connections", connection: "plant", sync: "" });
});

test("a search finds the connection that holds a table", () => {
  openConnections();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "raw.lines" } });
  expect(screen.getAllByRole("row")).toHaveLength(2);
  expect(screen.getByRole("button", { name: "Plant" })).toBeTruthy();
});

test("a connection shows only its own syncs", () => {
  const navigate = openConnections({ connection: "plant" });
  expect(screen.getByRole("heading", { name: "Plant" })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: "Table" })).toBeTruthy();
  expect(screen.queryByRole("columnheader", { name: "Connection" })).toBeNull();
  expect(screen.getAllByRole("row")).toHaveLength(3);
  fireEvent.click(screen.getByRole("button", { name: "Lines" }));
  expect(navigate).toHaveBeenLastCalledWith({ view: "connections", connection: "plant", sync: "copy_lines" });
  fireEvent.click(screen.getByRole("button", { name: "Back to connections" }));
  expect(navigate).toHaveBeenLastCalledWith({ view: "connections", connection: "", sync: "" });
});

test("the whole row opens a sync, and a resource without one opens nothing", () => {
  const navigate = openConnections({ connection: "uploads" });
  fireEvent.click(screen.getByText("No sync"));
  expect(screen.queryByRole("button", { name: "Shifts" })).toBeNull();
  expect(navigate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("raw.orders"));
  expect(navigate).toHaveBeenCalledExactlyOnceWith({ view: "connections", connection: "uploads", sync: file.name });
});

test("a link to a sync opens its connection and closing the panel stays there", () => {
  const navigate = openConnections({ sync: file.name });
  expect(screen.getByRole("heading", { name: "Uploads", hidden: true })).toBeTruthy();
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }));
  expect(navigate).toHaveBeenCalledWith({ view: "connections", connection: "uploads", sync: "" });
});

test("a connection that no longer exists is reported beside the list", () => {
  openConnections({ connection: "retired" });
  expect(screen.getByText("This connection is unavailable.")).toBeTruthy();
  expect(screen.getByRole("table", { name: "Connections" })).toBeTruthy();
});
