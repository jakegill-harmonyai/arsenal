import type {
  DraftSource,
  DraftRead,
  Lookup,
  PipelineDefinition,
  SnapshotRead,
  Source,
  PreviewRowRead,
} from "@/api/generated";

export type Sources = DraftRead["sources"];
export type Scope = { pipeline: string };
export type Rule = { column: string; lookup?: Lookup };
export function rule(source: DraftSource | undefined, field: string): Rule {
  const lookup = source?.lookups?.find((item) => field in item.columns);
  return { column: lookup?.columns[field] ?? source?.columns?.[field] ?? "", lookup };
}

export function describe(source: DraftSource | undefined, field: string) {
  const { column, lookup } = rule(source, field);
  if (!column) return "Unmapped";
  if (!lookup) return source?.table + "." + column;
  const keys = Object.entries(lookup.match)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([l, r]) => l + " = " + r)
    .join(", ");
  const when = lookup.effective;
  return (
    lookup.table +
    "." +
    column +
    " via " +
    source?.table +
    " (" +
    keys +
    ")" +
    (when ? " at " + when.at + " in [" + when.start + ", " + when.end + ")" : "")
  );
}

/** Name a column's origin in a narrow list, leaving its lookup conditions to `describe`. */
export function brief(source: DraftSource | undefined, field: string) {
  const { column, lookup } = rule(source, field);
  if (!column) return "Unmapped";
  return "← " + (lookup ? lookup.table.split(".").at(-1) + "." : "") + column;
}

export function coverage(pipeline: PipelineDefinition, sources: Sources) {
  const missing: string[] = [];
  const omitted: string[] = [];
  const inputs = Object.entries(pipeline.inputs).map(([name, input]) => {
    const source = sources[name];
    const fields = Object.keys(input.fields);
    const skipped = !!input.optional && !Object.hasOwn(sources, name);
    if (skipped) omitted.push(name);
    const mapped = fields.filter(
      (f) => source?.table && (input.key.includes(f) ? source.columns?.[f] : rule(source, f).column),
    );
    if (!skipped) fields.filter((f) => !mapped.includes(f)).forEach((f) => missing.push(name + "." + f));
    return { name, skipped, count: mapped.length, total: fields.length };
  });
  return { missing, omitted, inputs };
}

export function executable(sources: Sources): Record<string, Source> {
  return Object.fromEntries(
    Object.entries(sources).map(([key, s]) => {
      if (!s.table || !s.columns) throw new Error("Complete the mapping for " + key);
      return [key, { ...s, table: s.table, columns: s.columns }];
    }),
  );
}
export function sameSnapshot(a: SnapshotRead, b: SnapshotRead | undefined) {
  return a.table === b?.table && a.uuid === b.uuid && a.snapshot_id === b.snapshot_id;
}

/** The pipeline whose current result this table holds. */
export function publisher(table: string) {
  return table.startsWith("published.") ? table.slice("published.".length) : undefined;
}

/** A pipeline's own previous result always differs from the one it published last, so leave it out. */
export function sameInputs(pipeline: string, a: Record<string, SnapshotRead>, b: Record<string, SnapshotRead>) {
  const names = [a, b].map((pins) => Object.keys(pins).filter((table) => publisher(table) !== pipeline.split("@")[0]));
  return names[0].length === names[1].length && names[0].every((table) => sameSnapshot(a[table], b[table]));
}

export function matchGroup(row: PreviewRowRead) {
  const counts = row.lookups.map((item) => item.match_count);
  if (counts.includes(null)) return "Unknown";
  if (counts.some((n) => n !== null && n > 1)) return "Multiple";
  if (counts.includes(0)) return "None";
  return "One";
}
