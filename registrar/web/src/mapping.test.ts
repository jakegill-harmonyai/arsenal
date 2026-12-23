import { expect, it } from "vitest";
import { mappingChanges, replaceRequirements, type Mapping } from "./mapping";

const capability = {
  name: "qa",
  title: "Quality",
  version: 1,
  inputs: [
    {
      name: "totals",
      kind: "dataset" as const,
      fields: { site: { type: "string" as const } },
      key: ["site"],
    },
  ],
};
const binding = {
  capability: "qa",
  version: 1,
  input: "totals",
  resource: "counts@1",
  fields: { site: "plant" },
};
const saved: Mapping = {
  requirements: { capabilities: [capability] },
  bindings: [binding],
};

it("keeps assignments on reimport and reviews removal on a version change", () => {
  expect(replaceRequirements(saved, saved.requirements)).toEqual(saved);
  const next = replaceRequirements(saved, {
    capabilities: [{ ...capability, version: 2 }],
  });
  expect(next.bindings).toEqual([]);
  expect(mappingChanges(saved, next)).toHaveLength(2);
  expect(replaceRequirements(saved, null)).toEqual({
    requirements: null,
    bindings: [],
  });
});

it("reviews a changed field even if the publication stays the same", () => {
  const next = {
    ...saved,
    bindings: [{ ...binding, fields: { site: "facility" } }],
  };
  const diff = mappingChanges(saved, next);
  expect(diff).toHaveLength(1);
  expect(diff[0]).toContain("site ← plant");
  expect(diff[0]).toContain("site ← facility");
});
