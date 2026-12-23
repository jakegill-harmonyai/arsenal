import type { ReactNode } from "react";
import {
  AlertCircle,
  Box,
  LoaderCircle,
  KeyRound,
  CalendarClock,
  Link2,
  Table2,
  Type,
  Hash,
  ToggleLeft,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { getSourceOptions } from "@/api/generated/@tanstack/react-query.gen";
import type { SnapshotRead } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import {
  Combobox,
  ComboboxCollection,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxItem,
  ComboboxList,
  ComboboxTrigger,
  ComboboxValue,
  type ComboboxOption,
} from "@/components/ui/combobox";
import { message } from "./api";
import type { Definition } from "./catalog";

export function title(s: string) {
  const name = s.split("@")[0].replaceAll("_", " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}
export function label(item: Definition) {
  return item.kind === "Dataset" ? title(item.name) : item.name.replace(/([a-z0-9])([A-Z])/g, "$1 $2");
}

export const outputIcons = { "Object type": Box, "Link type": Link2, Dataset: Table2 };

function definitionOption(item: Definition) {
  return {
    value: item.name,
    label: label(item),
    description: item.kind + " · " + item.pipeline.id,
  };
}

function definitionOptions(items: Definition[]) {
  const options = items.map(definitionOption);
  // Different pipeline versions can have the same display name.
  const counts = new Map<string, number>();
  for (const { label } of options) counts.set(label, (counts.get(label) ?? 0) + 1);
  return options.map((option) => ({
    ...option,
    detail: counts.get(option.label)! > 1 ? option.value : undefined,
  }));
}

export function DefinitionPicker({
  current,
  items,
  open,
  lineage = false,
}: {
  current: Definition;
  items: Definition[];
  open: (item: Definition) => void;
  lineage?: boolean;
}) {
  const groups = Object.entries(outputIcons).flatMap(([kind, Icon]) => {
    const options = definitionOptions(items.filter((d) => d.kind === kind));
    return options.length ? [{ label: kind + "s", Icon, items: options }] : [];
  });
  return (
    <h1 className="min-w-0 truncate text-base font-semibold" aria-label={label(current)}>
      {items.length === 1 ? (
        label(current)
      ) : (
        <Combobox
          items={groups}
          value={definitionOption(current)}
          onValueChange={(option) => {
            const selected = items.find((d) => d.name === option?.value);
            if (selected && selected !== current) open(selected);
          }}
        >
          <ComboboxTrigger
            aria-label={lineage ? "Pipeline" : "Definition"}
            className="border-transparent pl-1 text-base font-semibold hover:bg-muted"
          >
            <ComboboxValue />
          </ComboboxTrigger>
          <ComboboxContent
            className="w-96 min-w-0 max-w-[min(var(--available-width),calc(100vw-1rem))]"
            searchPlaceholder={lineage ? "Find pipeline" : "Find definition"}
          >
            <ComboboxEmpty>No matches</ComboboxEmpty>
            <ComboboxList>
              {({ label, Icon, items }: (typeof groups)[number]) => (
                <ComboboxGroup key={label} items={items} className="not-first:mt-1 not-first:border-t">
                  <ComboboxGroupLabel className="px-2 py-1.5 text-xs font-medium text-muted-foreground">
                    {label}
                  </ComboboxGroupLabel>
                  <ComboboxCollection>
                    {(item: ComboboxOption & { detail?: string }) => (
                      <ComboboxItem key={item.value} value={item} description={item.detail} className="text-sm">
                        <span className="flex items-center gap-2 wrap-anywhere whitespace-normal">
                          <Icon className="text-muted-foreground" aria-hidden />
                          {item.label}
                        </span>
                      </ComboboxItem>
                    )}
                  </ComboboxCollection>
                </ComboboxGroup>
              )}
            </ComboboxList>
          </ComboboxContent>
        </Combobox>
      )}
    </h1>
  );
}
export function date(value: string) {
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}
export function Loading() {
  return (
    <div role="status" className="flex items-center gap-2 p-4 text-sm text-muted-foreground">
      <LoaderCircle className="size-4 animate-spin" />
      Loading…
    </div>
  );
}
export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex items-center gap-2 rounded-lg border border-destructive/30 p-3 text-sm text-destructive"
    >
      <AlertCircle className="size-4 shrink-0" />
      <span className="break-words">{message(error)}</span>
      {retry && (
        <Button variant="outline" size="sm" onClick={retry}>
          Retry
        </Button>
      )}
    </div>
  );
}
export function FieldIcon({ type, primary }: { type: string; primary?: boolean }) {
  const Icon = primary
    ? KeyRound
    : type === "instant"
      ? CalendarClock
      : type === "int" || type === "decimal"
        ? Hash
        : type === "boolean"
          ? ToggleLeft
          : Type;
  return <Icon aria-label={primary ? "Primary key" : type} className="size-4 shrink-0 text-muted-foreground" />;
}
export function Picker({
  label,
  value,
  choices,
  placeholder = "Select…",
  disabled,
  onChange,
  className,
  clear,
}: {
  label: string;
  value?: string | null;
  choices: (string | ComboboxOption)[];
  placeholder?: string;
  disabled?: boolean;
  onChange: (s: string) => void;
  className?: string;
  clear?: string;
}) {
  const items = choices.map((c) => (typeof c === "string" ? { value: c, label: c } : c));
  if (clear) items.unshift({ value: "", label: clear });
  const selected = items.find((c) => c.value === value) ?? (value ? { value, label: value } : null);
  return (
    <Combobox items={items} value={selected} onValueChange={(v) => v && onChange(v.value)} disabled={disabled}>
      <ComboboxTrigger aria-label={label} className={className ?? "w-full"}>
        <ComboboxValue placeholder={placeholder} />
      </ComboboxTrigger>
      <ComboboxContent className="min-w-56" searchPlaceholder={"Find " + label.toLowerCase()}>
        <ComboboxEmpty>No matches</ComboboxEmpty>
        <ComboboxList>
          {(item: ComboboxOption) => (
            <ComboboxItem key={item.value} value={item} badge={item.description} className="text-sm">
              {item.label}
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  );
}
export function useSource(table: string, preview: boolean) {
  return useQuery({
    ...getSourceOptions({ path: { table }, query: preview ? { preview_limit: 25 } : undefined }),
    staleTime: 15000,
  });
}
export function Modal({
  name,
  info,
  close,
  children,
}: {
  name: string;
  info?: string;
  close: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent className="gap-5 overflow-y-auto p-6 sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{name}</DialogTitle>
          {info && <DialogDescription>{info}</DialogDescription>}
        </DialogHeader>
        {children}
      </DialogContent>
    </Dialog>
  );
}
export function Snapshots({ inputs }: { inputs: Record<string, SnapshotRead> }) {
  return (
    <details className="text-xs text-muted-foreground">
      <summary className="cursor-pointer">Input snapshots ({Object.keys(inputs).length})</summary>
      <div className="mt-2 space-y-1">
        {Object.values(inputs).map((s) => (
          <div key={s.table} className="break-all font-mono">
            {s.table} · {s.snapshot_id}
          </div>
        ))}
      </div>
    </details>
  );
}
