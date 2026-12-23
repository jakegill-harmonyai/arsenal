import type {
  ApplicationRequirements,
  ContractRead,
  InputBinding,
} from "@/api/generated";

export type Mapping = {
  requirements: ApplicationRequirements | null;
  bindings: InputBinding[];
};

export function mapping(saved: ContractRead | null): Mapping {
  return {
    requirements: saved?.requirements ?? null,
    bindings: saved?.bindings ?? [],
  };
}

export function replaceRequirements(
  current: Mapping,
  requirements: ApplicationRequirements | null,
): Mapping {
  const bindings = current.bindings.filter((binding) =>
    requirements?.capabilities.some(
      (c) =>
        c.name === binding.capability &&
        c.version === binding.version &&
        c.inputs.some((i) => i.name === binding.input),
    ),
  );
  return { requirements, bindings };
}

export function alias(binding: InputBinding) {
  return binding.capability + "." + binding.input + "@" + binding.version;
}

export function assignments(binding?: InputBinding) {
  if (!binding) return "Unassigned";
  return [
    binding.resource,
    ...Object.entries(binding.fields ?? {})
      .sort()
      .map(([k, v]) => k + " ← " + v),
  ].join(" · ");
}

export function mappingChanges(before: Mapping, after: Mapping) {
  const changes: string[] = [];
  const previous = new Map(
    before.bindings.map((b) => [alias(b), assignments(b)]),
  );
  const next = new Map(after.bindings.map((b) => [alias(b), assignments(b)]));
  if (
    JSON.stringify(before.requirements) !== JSON.stringify(after.requirements)
  ) {
    const names = (m: Mapping) =>
      m.requirements?.capabilities
        .map((c) => c.title + " v" + c.version)
        .join(", ") ?? "None";
    changes.push("Requirements · " + names(before) + " → " + names(after));
  }
  for (const name of new Set([...previous.keys(), ...next.keys()])) {
    if (previous.get(name) !== next.get(name)) {
      changes.push(
        name +
          " · " +
          (previous.get(name) ?? "Unassigned") +
          " → " +
          (next.get(name) ?? "Unassigned"),
      );
    }
  }
  return changes;
}
