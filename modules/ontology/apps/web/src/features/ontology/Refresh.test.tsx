import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { DatasetRead, RefreshDecisionRead, RefreshPolicyStatus } from "@/api/generated";
import { DecisionHistory, readiness, RefreshSummary } from "./Refresh";

const instant = "2026-01-01T00:00:00Z";
const pipeline = "pairs@1";
const output: DatasetRead["output"] = { fields: { id: "string" }, key: ["id"] };
const publication: DatasetRead = {
  pipeline,
  output,
  run_id: 9,
  binding_id: 2,
  finished_at: instant,
  snapshot_id: "42",
  interface: null,
  relationships: {},
  measures: {},
};
const policy: RefreshPolicyStatus = {
  binding_id: 2,
  pipeline,
  revision: 1,
  mode: "on_change",
  enabled: true,
  activated_at: instant,
  updated_at: instant,
  next_due: null,
  inputs: {},
  decision: {
    pipeline,
    binding_id: 2,
    published_run_id: 9,
    active_run_id: null,
    state: "waiting",
    parents: { "gauges@1": 7 },
    tables: ["raw.results"],
    affected_by: [],
    changed_tables: ["raw.results"],
    changed_parents: [],
    binding_changed: false,
    runtime_changed: false,
    waiting_for: ["gauges@1"],
    blockers: [],
  },
};

function show(current?: RefreshPolicyStatus, error: Error | null = null) {
  const navigate = vi.fn();
  const selectRun = vi.fn();
  render(
    <RefreshSummary
      refresh={{ policy: current, pending: false, error }}
      publication={publication}
      navigate={navigate}
      selectRun={selectRun}
      items={[
        {
          name: "Gauge",
          kind: "Object type",
          interfaces: [],
          targets: {},
          pipeline: {
            id: "gauges@1",
            interface: null,
            inputs: {},
            output,
            relationships: {},
            measures: {},
            engines: ["duckdb"],
          },
        },
      ]}
      syncs={[
        {
          name: "import_results",
          destination: "raw.results",
          resource: "results",
          connection: "uploads",
          connector: "files",
          format: "csv",
          installed: true,
          latest_run: null,
          sheet: null,
          next_due: null,
          checkpoint: null,
        },
      ]}
    />,
  );
  return { navigate, selectRun };
}

test("a waiting link keeps its served run and points to the producer and changed sync", () => {
  const { navigate, selectRun } = show(policy);
  expect(screen.getByRole("region").textContent).toContain("Waiting for Gauge to publish.");
  fireEvent.click(screen.getByText("run #9"));
  expect(selectRun).toHaveBeenCalledWith(9);
  fireEvent.click(screen.getByText("Gauge"));
  expect(navigate).toHaveBeenCalledWith({ pipeline: "gauges@1", resource: "Gauge", node: "" });
  fireEvent.click(screen.getByText("raw.results"));
  expect(navigate).toHaveBeenCalledWith({ view: "connections", sync: "import_results" });
  expect(screen.queryByRole("button", { name: /retry|schedule|activate|pause|upload/i })).toBeNull();
});

test("a stopped attempt and a stale input remain distinct from the served publication", () => {
  const blocked = {
    ...policy,
    decision: {
      ...policy.decision,
      state: "blocked",
      waiting_for: [],
      blockers: [
        { reason: "expired_input", dependency: "raw.results" },
        { reason: "stopped_refresh", dependency: "12" },
      ],
    },
  } satisfies RefreshPolicyStatus;
  const { selectRun } = show(blocked);
  expect(screen.getByText("Stale input")).toBeTruthy();
  fireEvent.click(screen.getByText("Run #12"));
  fireEvent.click(screen.getByText("run #9"));
  expect(selectRun.mock.calls).toEqual([[12], [9]]);
  expect(readiness({ ...blocked, enabled: false })).toBe("Paused");
});

test("an unavailable policy list never implies manual refresh", () => {
  show(undefined, new Error("Unavailable"));
  expect(screen.getByRole("alert").textContent).toBe("Status unavailable");
  expect(screen.queryByText("Manual")).toBeNull();
  expect(screen.getByText("run #9")).toBeTruthy();
});

test("a submitted interval links the retry to its original run", () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const selectRun = vi.fn();
  const entry: RefreshDecisionRead = {
    id: 5,
    policy,
    cause: "interval",
    scheduled_for: instant,
    recorded_at: instant,
    slot_status: "submitted",
    run_status: "queued",
    retry_at: instant,
    run_id: 18,
  };
  client.setQueryData(["refresh-decisions", pipeline], { pageParams: [undefined], pages: [{ items: [entry] }] });
  render(
    <QueryClientProvider client={client}>
      <DecisionHistory pipeline={pipeline} selectRun={selectRun} />
    </QueryClientProvider>,
  );
  expect(screen.getByText("Interval · submitted")).toBeTruthy();
  expect(screen.getByText(/Retry after/)).toBeTruthy();
  fireEvent.click(screen.getByText("Run #18 · queued"));
  expect(selectRun).toHaveBeenCalledWith(18);
});
