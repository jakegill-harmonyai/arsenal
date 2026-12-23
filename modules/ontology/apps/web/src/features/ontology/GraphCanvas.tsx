import { useEffect, useEffectEvent, type ReactNode } from "react";
import {
  Background,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useReactFlow,
  useViewportStore,
  type Node,
  type Edge,
  type ReactFlowProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { Maximize, Minus, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const fit = { padding: { top: 60, x: 24, bottom: 24 }, maxZoom: 1.1 };

// Text is unreadable below the first scale, so small screens start at the second and pan.
const readable = { least: 0.45, start: 0.6 };

function GraphTools({ stacked, focus }: { stacked: boolean; focus?: string }) {
  const { zoomIn, zoomOut, fitView, getNodes, getNodesBounds, setViewport } = useReactFlow();
  const zoom = useViewportStore((s) => s.transform[2]);
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const ready = useNodesInitialized();
  const place = useEffectEvent(() => {
    const bounds = getNodesBounds(getNodes());
    if (!stacked || width / bounds.width >= readable.least) return void fitView(fit);
    const zoom = readable.start;
    if (focus) return void fitView({ nodes: [{ id: focus }], minZoom: zoom, maxZoom: zoom });
    void setViewport({ zoom, x: fit.padding.x - bounds.x * zoom, y: height / 2 - (bounds.y + bounds.height / 2) * zoom });
  });
  useEffect(() => {
    if (ready && width && height) place();
  }, [width, height, ready]);

  return (
    <div
      className={cn(
        "absolute right-3 z-10 flex items-center gap-0.5 border bg-background shadow-sm",
        stacked ? "bottom-3 flex-col-reverse rounded-[3px] border-slate-400/50 p-0.5" : "top-3 rounded-lg p-1",
      )}
    >
      <Button size="icon-sm" variant="ghost" title="Zoom out" aria-label="Zoom out" onClick={() => zoomOut()}>
        <Minus />
      </Button>
      <span className="w-10 text-center text-xs tabular-nums text-muted-foreground">{Math.round(zoom * 100)}%</span>
      <Button size="icon-sm" variant="ghost" title="Zoom in" aria-label="Zoom in" onClick={() => zoomIn()}>
        <Plus />
      </Button>
      <Button
        size="icon-sm"
        variant="ghost"
        className={cn(stacked && "order-first")}
        title="Fit graph"
        aria-label="Fit graph"
        onClick={() => fitView(fit)}
      >
        <Maximize />
      </Button>
    </div>
  );
}

export function GraphCanvas<N extends Node, E extends Edge>({
  name,
  plain = false,
  overlay,
  focus,
  ...props
}: Pick<ReactFlowProps<N, E>, "defaultNodes" | "nodeTypes" | "edges" | "edgeTypes" | "onPaneClick"> & {
  name: string;
  /** A flat canvas with stacked zoom controls leaves the upper corner to the overlay. */
  plain?: boolean;
  overlay?: ReactNode;
  /** Small screens center on this node. */
  focus?: string;
}) {
  return (
    <ReactFlowProvider>
      <section aria-label={name} className={cn("relative h-full", plain ? "[--xy-background-color:transparent] bg-[var(--tesla-cloud,#f5f5f5)] dark:bg-[var(--tesla-ink,#171a20)]" : "bg-muted/40")}>
        <GraphTools stacked={plain} focus={focus} />
        {overlay}
        <ReactFlow<N, E>
          {...props}
          proOptions={{ hideAttribution: true }}
          nodeOrigin={[0, 0.5]}
          nodesDraggable={false}
          nodesConnectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          elementsSelectable={false}
          deleteKeyCode={null}
          minZoom={0.12}
          maxZoom={2}
          fitView
          fitViewOptions={fit}
          zoomOnDoubleClick={false}
          zoomOnScroll={false}
          preventScrolling={false}
          aria-label={name}
        >
          {!plain && <Background gap={20} size={1} color="var(--color-slate-300)" />}
        </ReactFlow>
      </section>
    </ReactFlowProvider>
  );
}
