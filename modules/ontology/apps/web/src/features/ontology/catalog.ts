import type { GetObjectTypesResponse, DatasetRead, LinkType, PipelineDefinition } from "@/api/generated";

export const sections = [
  "Discover",
  "Object types",
  "Properties",
  "Link types",
  "Interfaces",
  "Datasets",
] as const;
export type Section = (typeof sections)[number];

export type Definition = {
  name: string;
  kind: "Object type" | "Link type" | "Dataset";
  pipeline: PipelineDefinition;
  interfaces: string[];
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
          interfaces: [],
          targets: { source: pair.source, target: pair.target },
          pipeline,
          publication,
        },
      ];
    const types = Object.entries(objectTypes).filter(([, t]) => t.pipeline === pipeline.id);
    if (!types.length)
      return [{ name: pipeline.id, kind: "Dataset", interfaces: [], targets: {}, pipeline, publication }];
    return types.map<Definition>(([name, t]) => ({
      name,
      kind: "Object type",
      // An API older than this page describes only the pipeline's own interface.
      interfaces: t.interfaces ?? (pipeline.interface ? [pipeline.interface] : []),
      targets: t.targets ?? {},
      pipeline,
      publication,
    }));
  });
}

/** Offer an unpublished version only until a later one is published. */
export function selectable(items: Definition[], current: Definition) {
  const parse = (item: Definition) => {
    const [name, version] = item.pipeline.id.split("@");
    return { name, version: Number(version) };
  };
  const published = items.filter((item) => item.publication).map(parse);
  return items.filter((item) => {
    const { name, version } = parse(item);
    return item === current || item.publication || !published.some((p) => p.name === name && p.version > version);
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
