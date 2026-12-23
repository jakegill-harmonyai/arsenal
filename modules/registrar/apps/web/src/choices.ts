import type { ContractResource, PublishedResource } from "@/api/generated";
export type Ref = Pick<ContractResource, "kind" | "name">;
export const labels = {
  object: "Object type",
  link: "Link type",
  dataset: "Dataset",
};
export const key = (r: Ref) => r.kind + ":" + r.name;
export function choose(
  choices: ContractResource[],
  r: Ref & Pick<PublishedResource, "definition">,
  provided: boolean | null,
) {
  const next = choices.filter((c) => key(c) !== key(r));
  if (provided !== null) next.push({ kind: r.kind, name: r.name, provided, definition: provided ? r.definition : null });
  return next;
}
export const stateName = (value?: boolean) =>
  value === undefined ? "Unselected" : value ? "Provided" : "Excluded";
export function changes(
  current: ContractResource[],
  draft: ContractResource[],
) {
  const old = new Map(current.map((c) => [key(c), c]));
  const next = new Map(draft.map((c) => [key(c), c]));
  const revised = (id: string) => old.get(id)?.provided && next.get(id)?.provided &&
    old.get(id)?.definition !== next.get(id)?.definition;
  return [...new Map([...current, ...draft].map((c) => [key(c), c])).values()]
    .filter((c) => old.get(key(c))?.provided !== next.get(key(c))?.provided || revised(key(c)))
    .map((c) => ({
      resource: c,
      from: revised(key(c)) ? "Previous definition" : stateName(old.get(key(c))?.provided),
      to: revised(key(c)) ? "Current definition" : stateName(next.get(key(c))?.provided),
    }));
}
export function issues(
  choices: ContractResource[],
  resources: PublishedResource[],
) {
  const known = new Map(resources.map((r) => [key(r), r]));
  const objects = new Set(
    choices.filter((c) => c.kind === "object" && c.provided).map((c) => c.name),
  );
  const unavailable = choices.filter((c) => !known.has(key(c)));
  const changed = choices.flatMap((c) => {
    const r = known.get(key(c));
    return r?.definition && c.provided && c.definition !== r.definition ? [r] : [];
  });
  const endpoints = new Set<string>();
  for (const c of choices) {
    const r = known.get(key(c));
    if (r?.kind === "link" && c.provided) {
      for (const name of [r.source, r.target])
        if (name && !objects.has(name)) endpoints.add(name);
    }
  }
  return { unavailable, changed, endpoints: [...endpoints] };
}
