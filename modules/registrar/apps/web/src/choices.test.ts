import { expect, it } from "vitest";
import type { PublishedResource, ContractResource } from "./api/generated";
import { choose, changes, issues } from "./choices";

const gauge: PublishedResource = {
  kind: "object",
  name: "Gauge",
  pipeline: "gauges@1",
  fields: ["ref"],
};
const link: PublishedResource = {
  kind: "link",
  name: "InspectedWith",
  source: "ProductionLot",
  target: "Gauge",
  pipeline: "lot_gauges@1",
  fields: [],
};

it("requires review after a definition changes or a legacy selection is loaded", () => {
  const current = { ...gauge, definition: "current" };
  for (const definition of [undefined, "old"]) {
    const saved = choose([], { ...gauge, definition }, true);
    expect(issues(saved, [current]).changed).toEqual([current]);
    const confirmed = choose(saved, current, true);
    expect(issues(confirmed, [current]).changed).toHaveLength(0);
    expect(changes(saved, confirmed)).toMatchObject([{ to: "Current definition" }]);
    expect(issues(choose(saved, current, false), [current]).changed).toHaveLength(0);
  }
});
it("keeps explicit exclusions distinct from unselected resources", () => {
  const included = choose([], gauge, true);
  const excluded = choose(included, gauge, false);
  expect(changes(included, excluded)).toMatchObject([
    { from: "Provided", to: "Excluded" },
  ]);
  expect(changes(excluded, [])).toMatchObject([
    { from: "Excluded", to: "Unselected" },
  ]);
  expect(choose(excluded, gauge, null)).toEqual([]);
});

it("checks both endpoints and distinguishes missing publications", () => {
  const draft: ContractResource[] = choose(
    choose([], link, true),
    gauge,
    false,
  );
  expect(issues(draft, [link, gauge]).endpoints).toEqual([
    "ProductionLot",
    "Gauge",
  ]);
  expect(issues(choose(draft, gauge, true), [link, gauge]).endpoints).toEqual([
    "ProductionLot",
  ]);
  expect(issues(draft, [gauge]).unavailable).toEqual([draft[0]]);
  expect(issues(choose(draft, link, false), [link, gauge]).endpoints).toEqual(
    [],
  );
});
it("ignores ordering and keeps different kinds with the same name separate", () => {
  const both = choose(
    choose([], gauge, true),
    { kind: "dataset", name: gauge.name },
    false,
  );
  expect(both).toHaveLength(2);
  expect(changes(both, [...both].reverse())).toHaveLength(0);
});
