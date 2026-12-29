import { lazy, Suspense, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Box,
  Braces,
  ChevronRight,
  Compass,
  Link2,
  List,
  Network,
  Search,
  Table2,
  Workflow,
} from "lucide-react";
import type { DatasetRead } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Table, TableHeader, TableHead, TableBody, TableRow, TableCell } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DefinitionPicker, FieldIcon, label, Loading, outputIcons, title } from "./shared";
import { matches, sections, type Definition, type ObjectLink } from "./catalog";
import type { Navigate, Route } from "./App";

export type ViewProps = {
  items: Definition[];
  route: Route;
  navigate: Navigate;
};
const icons = {
  Discover: Compass,
  "Object types": Box,
  Properties: List,
  "Link types": Link2,
  Interfaces: Braces,
  Datasets: Table2,
};
const Datasets = lazy(() => import("./Datasets"));
const RelationshipGraph = lazy(() => import("./RelationshipGraph"));

function PropertyTable({
  items,
  term = "",
  detail = false,
  links = [],
  open,
}: {
  items: Definition[];
  term?: string;
  detail?: boolean;
  links?: ObjectLink[];
  open: (d: Definition) => void;
}) {
  const rows = items.flatMap((item) =>
    Object.entries(item.pipeline.output.fields).flatMap(([name, type]) => {
      const { output } = item.pipeline;
      const targets = links.filter(({ from, output, field }) => !output && from === item && field === name);
      const key = output.key.includes(name);
      const nullable = output.nullable?.includes(name);
      const time = output.time_series?.includes(name);
      if (!matches(term, name, type, label(item), item.pipeline.id)) return [];
      return (
        <TableRow key={item.name + ":" + name}>
          <TableCell>
            <span className="flex items-center gap-2">
              {targets.length && !key ? (
                <Link2 className="size-4 text-muted-foreground" />
              ) : (
                <FieldIcon primary={key} type={type} />
              )}
              {name}
            </span>
          </TableCell>
          {!detail && (
            <TableCell>
              <Button variant="link" className="p-0" onClick={() => open(item)}>
                {label(item)}
                <ArrowUpRight />
              </Button>
            </TableCell>
          )}
          <TableCell>{type}</TableCell>
          <TableCell>
            {key ? "Primary key" : nullable ? "Nullable" : "Required"}
            {time && " · Time series"}
            {targets.map(
              ({ name: role, to }) =>
                to && (
                  <Button key={role} variant="link" className="ml-3 h-auto p-0" onClick={() => open(to)}>
                    {role} → {label(to)}
                  </Button>
                ),
            )}
          </TableCell>
        </TableRow>
      );
    }),
  );
  if (!rows.length) return <Empty />;
  return (
    <div className="rounded-lg border overflow-hidden">
      <Table>
        <TableHeader className="bg-muted/50">
          <TableRow>
            <TableHead>Property</TableHead>
            {!detail && <TableHead>Object type</TableHead>}
            <TableHead>Type</TableHead>
            <TableHead>{detail ? "Role" : "Constraint"}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>{rows}</TableBody>
      </Table>
    </div>
  );
}

function Empty() {
  return (
    <p role="status" className="py-8 text-sm text-muted-foreground">
      No matching resources.
    </p>
  );
}

export function Definitions({
  items,
  route,
  navigate,
  links,
  datasets,
}: ViewProps & { links: ObjectLink[]; datasets: DatasetRead[] }) {
  const [search, setSearch] = useState("");
  const objects = items.filter((d) => d.kind === "Object type");
  const interfaces = [...new Set(objects.flatMap((d) => d.interfaces))];
  const counts = {
    Discover: 0,
    "Object types": objects.length,
    Properties: objects.reduce((n, d) => n + Object.keys(d.pipeline.output.fields).length, 0),
    "Link types": links.length,
    Interfaces: interfaces.length,
    Datasets: datasets.length,
  };
  const section = route.section;
  const current = items.find((d) => d.pipeline.id === route.pipeline && (!route.resource || d.name === route.resource));
  const open = (d: Definition) =>
    navigate({
      resource: d.name,
      pipeline: d.pipeline.id,
      view: "ontology",
      tab: !route.pipeline && section === "Properties" && d.kind === "Object type" ? "properties" : undefined,
    });
  const visible = (d: Definition) =>
    matches(
      search,
      d.name,
      label(d),
      d.pipeline.id,
      ...d.interfaces,
      ...Object.keys(d.pipeline.output.fields),
      ...Object.keys(d.targets),
      ...Object.values(d.targets),
    );
  if (route.pipeline) {
    if (!current)
      return (
        <div className="space-y-4 p-5">
          <p role="alert">This pipeline has no matching ontology definition.</p>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => navigate({ view: "pipelines", pipeline: route.pipeline, resource: "" })}>
              Open in Pipelines
              <ArrowUpRight />
            </Button>
            <Button variant="outline" onClick={() => navigate({ pipeline: "" })}>
              Back to {section}
            </Button>
          </div>
        </div>
      );
    return (
      <DefinitionView
        current={current}
        items={items}
        links={links.filter(({ from, to, output }) => from === current || to === current || output === current)}
        route={route}
        navigate={navigate}
        open={open}
      />
    );
  }
  const results = (
    <Suspense fallback={<Loading />}>
      <Datasets datasets={datasets} selected={route.dataset} search={search} navigate={navigate} />
    </Suspense>
  );
  if (section === "Datasets" && route.dataset) return results;
  const showLinks = links.filter(({ from, to, output, link }) =>
    matches(
      search,
      link.name,
      link.forward,
      link.reverse,
      label(from),
      label(to),
      link.source_field,
      link.target_field,
      link.pipeline,
      output && label(output),
    ),
  );
  const relationships = showLinks.map(({ from, name, to, link, output, cardinality }) => (
    <div key={link.name} className="flex flex-wrap items-center gap-2 rounded-lg border px-4 py-3">
      <Link2 className="size-4 text-muted-foreground" />
      <Button size="sm" variant="link" className="px-0" onClick={() => open(from)}>
        {label(from)}
      </Button>
      <ArrowRight className="size-4 text-muted-foreground" />
      {output ? (
        <Button size="sm" variant="outline" onClick={() => open(output)}>
          {label(output)}
        </Button>
      ) : (
        <Badge variant="secondary">{name}</Badge>
      )}
      <ArrowRight className="size-4 text-muted-foreground" />
      <Button size="sm" variant="link" className="px-0" onClick={() => open(to)}>
        {label(to)}
      </Button>
      <span className="ml-auto text-muted-foreground text-xs">
        {cardinality} · {output ? "Join table" : "Foreign key"}
      </span>
    </div>
  ));
  function objectCards() {
    const filtered = objects.filter(visible);
    if (!filtered.length) return null;
    return (
      <section className="space-y-3">
        {section === "Discover" && (
          <h2 className="text-base font-semibold">
            Object types <span className="ml-1 text-sm text-muted-foreground font-normal">{filtered.length}</span>
          </h2>
        )}
        <div className="grid gap-4 xl:grid-cols-2 2xl:grid-cols-3">
          {filtered.map((d) => {
            const count = Object.keys(d.pipeline.output.fields).length;
            const linkCount = links.filter((l) => l.from === d || l.to === d).length;
            return (
              <Button
                key={d.name}
                aria-label={"Open " + label(d)}
                variant="outline"
                className="flex h-auto min-w-0 flex-col items-stretch gap-4 p-4 text-left font-normal"
                onClick={() => open(d)}
              >
                <span className="flex items-center gap-3">
                  <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-muted">
                    <Box className="size-5" />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-semibold">{label(d)}</span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {d.interfaces.join(" · ") || d.pipeline.id}
                    </span>
                  </span>
                  <ChevronRight className="ml-auto shrink-0 text-muted-foreground" />
                </span>
                <span className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                  {count} {count === 1 ? "property" : "properties"}
                  <span>·</span>
                  {linkCount} {linkCount === 1 ? "link" : "links"}
                </span>
                <span className="flex items-center gap-2 border-t pt-3 text-xs">
                  <Workflow className="text-muted-foreground" />
                  <span className="truncate">{title(d.pipeline.id)}</span>
                  <span className="ml-auto flex items-center gap-1.5 text-muted-foreground">
                    {d.publication && <span className="size-1.5 rounded-full bg-emerald-600" />}
                    {d.publication ? "Published" : "Unpublished"}
                  </span>
                </span>
              </Button>
            );
          })}
        </div>
      </section>
    );
  }
  const groups = interfaces.filter((i) => objects.some((d) => d.interfaces.includes(i) && visible(d)));
  function resources() {
    switch (section) {
      case "Discover":
        return (
          <>
            {objectCards()}
            {relationships.length > 0 && (
              <section className="space-y-3">
                <h2 className="text-base font-semibold">
                  Link types{" "}
                  <span className="ml-1 text-sm font-normal text-muted-foreground">{relationships.length}</span>
                </h2>
                {relationships}
              </section>
            )}
            {!objects.some(visible) && !relationships.length && <Empty />}
          </>
        );
      case "Object types":
        return objectCards() ?? <Empty />;
      case "Link types":
        return relationships.length ? relationships : <Empty />;
      case "Interfaces":
        return groups.length ? (
          groups.map((i) => (
            <section key={i} className="space-y-2 rounded-lg border p-4">
              <h2 className="flex items-center gap-2 font-medium">
                <Braces className="size-4" />
                {i}
              </h2>
              {objects
                .filter((d) => d.interfaces.includes(i))
                .map((d) => (
                  <Button key={d.name} variant="link" onClick={() => open(d)}>
                    {label(d)}
                    <ArrowUpRight />
                  </Button>
                ))}
            </section>
          ))
        ) : (
          <Empty />
        );
      case "Properties":
        return <PropertyTable items={objects} term={search} open={open} />;
      case "Datasets":
        return results;
    }
  }
  return (
    <div className="md:grid md:grid-cols-[13rem_minmax(0,1fr)] xl:grid-cols-[15rem_minmax(0,1fr)]">
      <aside className="border-b p-3 md:border-b-0 md:border-r md:min-h-[calc(100dvh-3.5rem)]">
        <nav aria-label="Ontology resources" className="flex gap-1 overflow-auto md:flex-col">
          {sections.map((s) => {
            const Icon = icons[s];
            return (
              <div key={s}>
                {s === "Object types" && (
                  <h2 className="mb-2 mt-5 px-2 text-xs font-medium text-muted-foreground max-md:hidden">Resources</h2>
                )}
                <Button
                  variant={s === section ? "secondary" : "ghost"}
                  className="h-9 w-full justify-start font-normal"
                  aria-current={section === s ? "page" : undefined}
                  onClick={() => navigate({ pipeline: "", dataset: "", section: s })}
                >
                  <Icon />
                  {s}
                  {s !== "Discover" && (
                    <span className="ml-auto pl-2 text-xs text-muted-foreground tabular-nums">{counts[s]}</span>
                  )}
                </Button>
              </div>
            );
          })}
        </nav>
      </aside>
      <div className="mx-auto w-full min-w-0 max-w-6xl space-y-7 p-5 lg:p-8">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-2xl font-semibold tracking-tight">{section}</h1>
          <div className="relative w-full sm:max-w-72">
            <Search className="absolute left-2.5 top-2 size-4 text-muted-foreground" />
            <Input
              type="search"
              aria-label="Search resources"
              placeholder="Search resources…"
              className="pl-8"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </header>
        {!items.length && section !== "Datasets" ? (
          <p role="status" className="py-8 text-muted-foreground">
            No ontology definitions yet.
          </p>
        ) : (
          resources()
        )}
      </div>
    </div>
  );
}

function DefinitionView({
  current,
  links,
  items,
  route,
  navigate,
  open,
}: ViewProps & {
  current: Definition;
  links: ObjectLink[];
  open: (item: Definition) => void;
}) {
  const tab = route.tab ?? (links.length ? "relationships" : "properties");
  const Icon = outputIcons[current.kind];
  const pair = links.find((l) => l.output === current);
  return (
    <section className="flex h-[calc(100dvh-3.5rem)] min-w-0 flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <Button
            aria-label={"Back to " + route.section}
            size="icon-sm"
            variant="ghost"
            onClick={() => navigate({ pipeline: "" })}
          >
            <ArrowLeft />
          </Button>
          <Icon className="size-4 shrink-0 text-muted-foreground" aria-label={current.kind} />
          <DefinitionPicker {...{ current, items, open }} />
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => navigate({ view: "pipelines", pipeline: current.pipeline.id, resource: current.name })}
        >
          <Workflow />
          View lineage
          <ArrowUpRight />
        </Button>
      </header>
      {pair ? (
        <div className="mx-auto w-full max-w-6xl space-y-4 overflow-auto p-4 md:p-6">
          <div className="flex items-center gap-2">
            <Badge variant="secondary">{pair.cardinality}</Badge>
            <span className="text-muted-foreground">Join table · {current.pipeline.id}</span>
          </div>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Object type</TableHead>
                <TableHead>Link column</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Related type</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {[
                { from: pair.from, field: pair.link.source_field, role: pair.link.forward, to: pair.to },
                { from: pair.to, field: pair.link.target_field, role: pair.link.reverse, to: pair.from },
              ].map(({ from, field, role, to }) => (
                <TableRow key={field}>
                  <TableCell>
                    <Button variant="link" className="px-0" onClick={() => open(from)}>
                      {label(from)}
                    </Button>
                  </TableCell>
                  <TableCell>{field} → ref</TableCell>
                  <TableCell>{role}</TableCell>
                  <TableCell>{label(to)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : current.kind === "Object type" ? (
        <Tabs
          value={tab}
          onValueChange={(value) => navigate({ tab: value === "properties" ? "properties" : "relationships" })}
          className="min-h-0 flex-1 gap-0"
        >
          <div className="border-b px-4 py-1">
            <TabsList variant="line" aria-label="Object type">
              <TabsTrigger value="properties">
                <List />
                Properties
              </TabsTrigger>
              <TabsTrigger value="relationships">
                <Network />
                Relationships
              </TabsTrigger>
            </TabsList>
          </div>
          <TabsContent value="properties" className="min-h-0 overflow-auto">
            <div className="mx-auto w-full max-w-6xl p-4 md:p-6">
              <PropertyTable items={[current]} detail links={links} open={open} />
            </div>
          </TabsContent>
          <TabsContent value="relationships" className="min-h-0">
            {!links.length ? (
              <p role="status" className="p-6 text-muted-foreground">
                No relationships are defined for {label(current)}.
              </p>
            ) : (
              <Suspense fallback={<Loading />}>
                <RelationshipGraph {...{ current, links, open }} />
              </Suspense>
            )}
          </TabsContent>
        </Tabs>
      ) : (
        <p role="alert" className="p-6">
          The link endpoints are unavailable.
        </p>
      )}
    </section>
  );
}
