import { lazy, Suspense, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Boxes, Workflow } from "lucide-react";
import {
  getObjectTypesOptions,
  getDatasetsOptions,
  getLinkTypesOptions,
  getPipelinesOptions,
} from "@/api/generated/@tanstack/react-query.gen";
import { Button } from "@/components/ui/button";
import { ErrorNotice, Loading } from "./shared";
import { definitions, linksOf, sections, type Section } from "./catalog";
import { Definitions } from "./Definitions";

const Connections = lazy(() => import("./Connections"));
const Datasets = lazy(() => import("./Datasets"));
const Pipelines = lazy(() => import("./Pipelines"));
type Host = { location: URL; basePath: string; navigate: (url: string) => void };
export type Route = {
  view: "ontology" | "pipelines" | "datasets" | "connections";
  sync?: string;
  pipeline: string;
  dataset: string;
  resource: string;
  section: Section;
  tab?: "relationships" | "properties";
  node: string;
};
export type Navigate = (changes: Partial<Route>) => void;

function readRoute(url: URL): Route {
  const q = url.searchParams;
  const pipeline = q.get("pipeline") ?? "";
  const view = q.get("view");
  const graph =
    url.pathname.endsWith("/pipelines") || view === "mappings" || (pipeline && !view && !q.has("resource"));
  const input = q.get("input");
  const tab = q.get("tab");
  return {
    view: graph ? (view === "datasets" || view === "connections" ? view : "pipelines") : "ontology",
    sync: view === "connections" ? (q.get("sync") ?? "") : "",
    pipeline,
    dataset: view === "datasets" ? (q.get("dataset") ?? "") : "",
    resource: q.get("resource") ?? "",
    tab: tab === "properties" || tab === "relationships" ? tab : undefined,
    section: sections.find((s) => s === q.get("section")) ?? "Discover",
    node: q.get("node") ?? (input ? "map:" + input : ""),
  };
}

export function App({ host }: { host?: Host }) {
  const [local, setLocal] = useState(() => new URL(location.href));
  const route = readRoute(host?.location ?? local);
  const pipelines = route.view !== "ontology";
  const types = useQuery(getObjectTypesOptions());
  const links = useQuery(getLinkTypesOptions());
  const pipelineDefinitions = useQuery(getPipelinesOptions());
  const catalog = useQuery({ ...getDatasetsOptions(), staleTime: 30000 });
  useEffect(() => {
    if (host) return;
    const pop = () => setLocal(new URL(location.href));
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, [host]);
  useEffect(() => {
    if (!host) document.title = pipelines ? "Pipelines" : "Ontology";
  }, [pipelines, host]);

  const navigate: Navigate = (changes) => {
    const view = changes.view ?? route.view;
    // Keep the original lineage selection when browsing datasets or connections.
    const reset = view !== route.view && (view === "ontology" || route.view === "ontology");
    const pipeline = changes.pipeline ?? (reset ? "" : route.pipeline);
    const q = new URLSearchParams();
    if (view === "connections") {
      q.set("view", view);
      const sync = changes.sync ?? route.sync;
      if (sync) q.set("sync", sync);
    }
    if (view === "datasets") {
      q.set("view", "datasets");
      const dataset = changes.dataset ?? route.dataset;
      if (dataset) q.set("dataset", dataset);
    }
    if (pipeline) q.set("pipeline", pipeline);
    // Keep the exact definition and its tab on a round trip through lineage.
    // One pipeline can back several object types.
    const resource = changes.resource ?? (pipeline && pipeline === route.pipeline ? route.resource : "");
    const section = changes.section ?? route.section;
    const tab = changes.tab ?? (resource && resource === route.resource ? route.tab : undefined);
    if (section !== "Discover") q.set("section", section);
    if (resource) q.set("resource", resource);
    if (resource && tab) q.set("tab", tab);
    if (view !== "ontology") {
      const node = changes.node ?? (!reset && pipeline === route.pipeline ? route.node : "");
      if (node) q.set("node", node);
    }
    const path = (host?.basePath ?? "") + (view === "ontology" ? "" : "/pipelines");
    const url = (path || "/") + (q.size ? "?" + q : "");
    if (host) host.navigate(url);
    else {
      if (url !== location.pathname + location.search) window.history.pushState(null, "", url);
      setLocal(new URL(location.href));
    }
  };
  const failed = [types, links, pipelineDefinitions, catalog].find((q) => q.error);
  if (failed) return <ErrorNotice error={failed.error} retry={() => failed.refetch()} />;
  if (!types.data || !links.data || !pipelineDefinitions.data || !catalog.data) return <Loading />;
  const linkTypes = links.data;
  const outputs = definitions(types.data, pipelineDefinitions.data, catalog.data, linkTypes);
  const items = pipelines ? outputs : outputs.filter((output) => output.kind !== "Dataset");
  const props = { items, route, navigate };
  function content() {
    if (route.view === "connections" || (pipelines && !outputs.length)) return <Connections {...props} />;
    if (route.view === "datasets") return <Datasets {...props} />;
    if (!outputs.length)
      return (
        <p role="status" className="p-8 text-muted-foreground">
          No pipelines are configured.
        </p>
      );
    const pipeline = route.pipeline
      ? outputs.find((d) => d.pipeline.id === route.pipeline)?.pipeline
      : outputs[0].pipeline;
    if (!pipeline)
      return (
        <div className="space-y-3 p-8">
          <p>This pipeline is unavailable.</p>
          <Button variant="outline" onClick={() => navigate({ view: "ontology", pipeline: "", section: "Discover" })}>
            Open ontology
          </Button>
        </div>
      );
    if (route.view === "pipelines") return <Pipelines {...props} pipeline={pipeline} key={pipeline.id} />;
    return <Definitions {...props} links={linksOf(items, linkTypes)} key={route.section + ":" + route.resource} />;
  }
  return (
    <div className="text-sm">
      {!host && (
        <nav className="flex h-14 items-center gap-2 border-b px-4" aria-label="Workspace">
          <Button
            variant={!pipelines ? "secondary" : "ghost"}
            aria-current={!pipelines ? "page" : undefined}
            onClick={() => navigate({ view: "ontology", pipeline: "", section: "Discover" })}
          >
            <Boxes />
            Ontology
          </Button>
          <Button
            variant={pipelines ? "secondary" : "ghost"}
            aria-current={pipelines ? "page" : undefined}
            onClick={() => navigate({ view: "pipelines", pipeline: "", node: "" })}
          >
            <Workflow />
            Pipelines
          </Button>
        </nav>
      )}
      <Suspense fallback={<Loading />}>{content()}</Suspense>
    </div>
  );
}
