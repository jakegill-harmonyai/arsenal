import { useEffect } from "react";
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

const fit = { padding: { top: 60, x: 24, bottom: 24 }, maxZoom: 1.1 };

function GraphTools() {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  const zoom = useViewportStore((s) => s.transform[2]);
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const ready = useNodesInitialized();
  useEffect(() => {
    if (ready && width && height) void fitView(fit);
  }, [width, height, ready, fitView]);

  return (
    <div className="absolute top-3 right-3 z-10 flex items-center gap-0.5 rounded-lg border bg-background p-1 shadow-sm">
      <Button size="icon-sm" variant="ghost" title="Zoom out" aria-label="Zoom out" onClick={() => zoomOut()}>
        <Minus />
      </Button>
      <span className="w-10 text-center text-xs tabular-nums text-muted-foreground">{Math.round(zoom * 100)}%</span>
      <Button size="icon-sm" variant="ghost" title="Zoom in" aria-label="Zoom in" onClick={() => zoomIn()}>
        <Plus />
      </Button>
      <Button size="icon-sm" variant="ghost" title="Fit graph" aria-label="Fit graph" onClick={() => fitView(fit)}>
        <Maximize />
      </Button>
    </div>
  );
}

export function GraphCanvas<N extends Node, E extends Edge>({
  name,
  ...props
}: Pick<ReactFlowProps<N, E>, "defaultNodes" | "nodeTypes" | "edges" | "edgeTypes" | "onPaneClick"> & {
  name: string;
}) {
  return (
    <ReactFlowProvider>
      <section aria-label={name} className="relative h-full bg-muted/40">
        <GraphTools />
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
          <Background gap={20} size={1} color="var(--color-slate-300)" />
        </ReactFlow>
      </section>
    </ReactFlowProvider>
  );
}
