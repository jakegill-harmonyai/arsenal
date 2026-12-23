import { useLayoutEffect, useRef, useState } from "react";
import {
  BaseEdge,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  Position,
  getBezierPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { Box, Link2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Definition, ObjectLink } from "./catalog";
import { GraphCanvas } from "./GraphCanvas";
import { FieldIcon, label } from "./shared";

type Props = {
  current: Definition;
  links: ObjectLink[];
  open: (item: Definition) => void;
};
type ObjectNode = Node<
  {
    item: Definition;
    selected: boolean;
    vertical: boolean;
    fields: string[];
    references: string[];
    target: boolean;
    open: Props["open"];
  },
  "object"
>;
type LinkEdge = Edge<{ links: ObjectLink[]; open: Props["open"] }, "relationship">;

function ObjectCard({ data }: NodeProps<ObjectNode>) {
  const { item, fields, references, selected, target, vertical, open } = data;
  const { output } = item.pipeline;
  const remaining = Object.keys(output.fields).length - fields.length;
  const card = (
    <>
      <span className="flex items-center gap-2 border-b px-3 py-3 font-semibold">
        <Box className="size-4 shrink-0 text-violet-600" />
        <span className="truncate" title={item.name}>
          {label(item)}
        </span>
      </span>
      <span className="block py-1">
        {fields.map((field) => {
          const primary = output.key.includes(field);
          const reference = references.includes(field);
          const type = output.fields[field];
          return (
            <span
              key={field}
              title={field}
              className={cn(
                "relative flex h-8 items-center gap-2 px-3 text-xs font-normal",
                (reference || (primary && target)) &&
                  "bg-violet-500/10 font-medium text-violet-700 dark:text-violet-300",
              )}
            >
              {!vertical && primary && target && (
                <Handle type="target" position={Position.Left} className="invisible" />
              )}
              {!vertical && reference && (
                <Handle type="source" id={field} position={Position.Right} className="invisible" />
              )}
              {reference && !primary ? (
                <Link2 className="size-4 shrink-0" />
              ) : (
                <FieldIcon type={type} primary={primary} />
              )}
              <span className="truncate">{field}</span>
              <span className="ml-auto text-muted-foreground">{type}</span>
            </span>
          );
        })}
        {remaining > 0 && (
          <span className="block px-3 py-1.5 text-xs text-muted-foreground">+ {remaining} more properties</span>
        )}
      </span>
    </>
  );
  const style = "block h-auto w-60 rounded-lg border bg-card p-0 text-left text-sm text-card-foreground shadow-sm";
  return (
    <>
      {vertical && target && <Handle type="target" position={Position.Top} className="invisible" />}
      {selected ? (
        <div aria-current="true" className={cn(style, "border-violet-500 ring-2 ring-violet-500/15")}>
          {card}
        </div>
      ) : (
        <Button
          variant="outline"
          className={cn(style, "pointer-events-auto nopan")}
          aria-label={label(item)}
          onClick={() => open(item)}
        >
          {card}
        </Button>
      )}
      {!!references.length && (
        <Handle
          type="source"
          id="group:source"
          position={vertical ? Position.Bottom : Position.Right}
          className="invisible"
        />
      )}
    </>
  );
}

function LinkLabel(props: EdgeProps<LinkEdge>) {
  const [path, x, y] = getBezierPath(props);
  const roles = props.data?.links ?? [];
  return (
    <>
      <BaseEdge path={path} markerEnd={props.markerEnd} style={props.style} />
      <EdgeLabelRenderer>
        <div
          className="absolute max-w-44 space-y-1 rounded-md border bg-background px-3 py-1.5 text-center text-xs shadow-xs"
          style={{ transform: "translate(-50%, -50%) translate(" + x + "px," + y + "px)" }}
        >
          {roles.map(({ name, field, output, cardinality }) => (
            <div key={name}>
              {output ? (
                <Button
                  variant="link"
                  size="sm"
                  className="pointer-events-auto nodrag nopan h-auto max-w-full p-0 text-xs"
                  onClick={() => props.data?.open(output)}
                >
                  <Link2 className="size-3" />
                  <span className="truncate">{label(output)}</span>
                </Button>
              ) : (
                <div className="truncate font-medium" title={name}>
                  {name.replaceAll("_", " ")}
                </div>
              )}
              {!output && roles.length > 1 && (
                <div className="truncate" title={field}>
                  {field}
                </div>
              )}
              <div className="text-muted-foreground">{cardinality}</div>
            </div>
          ))}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}

const nodeTypes = { object: ObjectCard };
const edgeTypes = { relationship: LinkLabel };

export default function RelationshipGraph({ current, links, open }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const [vertical, setVertical] = useState(false);
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setVertical(entry.contentRect.width < 620));
    observer.observe(container.current!);
    return () => observer.disconnect();
  }, []);

  const nodes: ObjectNode[] = [];
  const edges: LinkEdge[] = [];
  function add(id: string, item: Definition, x: number, y: number, connected: ObjectLink[]) {
    const { output } = item.pipeline;
    const references = connected.filter((l) => l.from === item).map((l) => l.field);
    const important = new Set([...output.key, ...references]);
    const all = Object.keys(output.fields);
    // Keep all endpoint properties visible, even on wide object types.
    const others = all.filter((f) => !important.has(f)).slice(0, Math.max(0, 6 - important.size));
    const fields = all.filter((f) => important.has(f) || others.includes(f));
    nodes.push({
      id,
      type: "object",
      position: vertical ? { x: y, y: x } : { x, y },
      data: {
        item,
        selected: id === "focus",
        vertical,
        fields,
        references,
        target: connected.some((l) => l.to === item),
        open,
      },
    });
  }
  add("focus", current, 0, 0, links);
  // Keep direction stable when traversing the link. Group multiple roles
  // between the same types so their labels never draw over each other.
  for (const incoming of [true, false]) {
    const peers = new Map<Definition, ObjectLink[]>();
    for (const link of links) {
      if (incoming !== (link.from !== current)) continue;
      const peer = incoming ? link.from : link.to;
      if (!peer) continue;
      const group = peers.get(peer) ?? [];
      group.push(link);
      peers.set(peer, group);
    }
    const pitch = Math.max(360, ...Array.from(peers.values(), (group) => 112 * group.length + 80));
    let y = (-(peers.size - 1) * pitch) / 2;
    for (const [peer, group] of peers) {
      const id = (incoming ? "in:" : "out:") + peer.name;
      const distance = vertical ? 340 + 60 * (group.length - 1) : 464;
      add(id, peer, incoming ? -distance : distance, y, group);
      edges.push({
        id,
        type: "relationship",
        source: incoming ? id : "focus",
        target: incoming ? "focus" : id,
        sourceHandle: vertical || group.length > 1 ? "group:source" : group[0].field,
        data: { links: group, open },
        markerEnd: { type: MarkerType.ArrowClosed, color: "var(--color-violet-500)", width: 15, height: 15 },
        style: { stroke: "var(--color-violet-500)", strokeWidth: 1.5 },
      });
      y += pitch;
    }
  }
  return (
    <div className="h-full" ref={container}>
      <ul className="sr-only" aria-label="Declared relationships">
        {links.map((l) => (
          <li key={l.from.name + "." + l.name}>
            {l.from.name}.{l.field} → {l.name} → {l.to.name} ({l.cardinality})
          </li>
        ))}
      </ul>
      <GraphCanvas
        key={vertical ? "vertical" : "horizontal"}
        name="Relationship graph"
        defaultNodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
      />
    </div>
  );
}
