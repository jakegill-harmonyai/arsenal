import type { GetObjectTypesResponse, DatasetRead, LinkType, PipelineDefinition } from "@/api/generated";

export const sections = [
  "Discover",
  "Object types",
  "Properties",
  "Link types",
  "Interfaces",
] as const;
export type Section = (typeof sections)[number];

export type Definition = {
  name: string;
  kind: "Object type" | "Link type" | "Dataset";
  pipeline: PipelineDefinition;
  targets: Record<string, string>;
  publication?: DatasetRead;
};

export type ObjectLink = ReturnType<typeof linksOf>[number];

export function definitions(
  objectTypes: GetObjectTypesResponse,
  pipelines: PipelineDefinition[],
  datasets: DatasetRead[],
  links: LinkType[],
): Definition[] {
  const published = new Map(datasets.map((d) => [d.pipeline, d]));
  const pairs = new Map(links.filter((l) => l.backing === "join_table").map((l) => [l.pipeline, l]));
  return pipelines.flatMap<Definition>((pipeline) => {
    const publication = published.get(pipeline.id);
    const pair = pairs.get(pipeline.id);
    if (pair)
      return [
        {
          name: pair.name,
          kind: "Link type",
          targets: { source: pair.source, target: pair.target },
          pipeline,
          publication,
        },
      ];
    const types = Object.entries(objectTypes).filter(([, t]) => t.pipeline === pipeline.id);
    if (!types.length) return [{ name: pipeline.id, kind: "Dataset", targets: {}, pipeline, publication }];
    return types.map<Definition>(([name, t]) => ({
      name,
      kind: "Object type",
      targets: t.targets ?? {},
      pipeline,
      publication,
    }));
  });
}

const cardinalities = { one_to_one: "One to one", many_to_one: "Many to one", many_to_many: "Many to many" };

export function linksOf(items: Definition[], links: LinkType[]) {
  const objects = new Map(items.filter((d) => d.kind === "Object type").map((d) => [d.name, d]));
  const outputs = new Map(items.filter((d) => d.kind === "Link type").map((d) => [d.name, d]));
  return links.flatMap((link) => {
    const from = objects.get(link.source);
    const to = objects.get(link.target);
    if (!from || !to) return [];
    return [
      {
        from,
        to,
        link,
        name: link.forward,
        output: outputs.get(link.name),
        field: link.backing === "foreign_key" ? link.target_field : "ref",
        cardinality: cardinalities[link.cardinality],
      },
    ];
  });
}

export function matches(term: string, ...values: (string | null | undefined)[]) {
  const text = values.filter(Boolean).join(" ").toLowerCase().replaceAll("_", " ");
  return term
    .trim()
    .toLowerCase()
    .replaceAll("_", " ")
    .split(/\s+/)
    .every((word) => text.includes(word));
}
