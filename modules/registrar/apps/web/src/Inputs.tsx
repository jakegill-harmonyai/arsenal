import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Eye, FileJson, Unlink } from "lucide-react";
import { useRegistrar } from "@/api/registrar";
import type {
  ApplicationInput,
  ApplicationRequirements,
  Capability,
  ContractResource,
  InputEvaluation,
  InputField,
  PublishedResource,
} from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { labels, key } from "./choices";
import { alias, replaceRequirements, type Mapping } from "./mapping";
import { PreviewDialog } from "./PreviewDialog";

type Props = {
  value: Mapping;
  onChange: (value: Mapping) => void;
  evaluation?: InputEvaluation;
  resources: PublishedResource[];
  choices: ContractResource[];
};

function RequirementsDialog({
  value,
  onChange,
  close,
}: Pick<Props, "value" | "onChange"> & { close: () => void }) {
  const api = useRegistrar();
  const [text, setText] = useState(
    value.requirements ? JSON.stringify(value.requirements, null, 2) : "",
  );
  const [fileError, setFileError] = useState("");
  const validate = useMutation({
    mutationFn: async () => {
      const requirements: ApplicationRequirements = JSON.parse(text);
      if (!requirements) throw new Error("Supply a requirements document.");
      const result = await api.evaluate({
        revision: 0,
        resources: [],
        requirements,
        bindings: [],
      });
      return result.requirements;
    },
    onSuccess: (requirements) => {
      onChange(replaceRequirements(value, requirements));
      close();
    },
  });
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent className="sm:max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Application requirements</DialogTitle>
          <DialogDescription>
            Choose the application's JSON file or paste its
            ApplicationRequirements. Changing a capability version clears its
            assignments for review.
          </DialogDescription>
        </DialogHeader>
        <Input
          type="file"
          aria-label="Requirements file"
          accept=".json,application/json"
          disabled={validate.isPending}
          onChange={async (e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            try {
              setText(await file.text());
              setFileError("");
              validate.reset();
            } catch {
              setFileError("Could not read this file.");
            }
          }}
        />
        <Textarea
          aria-label="ApplicationRequirements JSON"
          className="font-mono min-h-48 max-h-80"
          value={text}
          disabled={validate.isPending}
          placeholder='{"capabilities": […]}'
          onChange={(e) => {
            setText(e.target.value);
            validate.reset();
            setFileError("");
          }}
        />
        {(fileError || validate.error) && (
          <p role="alert" className="text-destructive">
            {fileError || validate.error?.message}
          </p>
        )}
        <DialogFooter>
          {value.requirements && (
            <Button
              variant="outline"
              disabled={validate.isPending}
              onClick={() => {
                onChange(replaceRequirements(value, null));
                close();
              }}
            >
              Remove requirements
            </Button>
          )}
          <Button
            disabled={!text.trim() || !!fileError || validate.isPending}
            onClick={() => validate.mutate()}
          >
            Apply to draft
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function describe(field: InputField) {
  return [
    field.type,
    field.value_type,
    field.nullable ? "nullable" : "required",
    field.grain && "grain " + field.grain,
    field.unit && "unit " + field.unit,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function Inputs({
  value,
  onChange,
  resources,
  choices,
  evaluation,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [expanded, setExpanded] = useState("");
  const [preview, setPreview] = useState<{
    resource: PublishedResource;
    fields?: Record<string, string>;
  }>();
  const provided = new Set(choices.filter((r) => r.provided).map(key));
  const selected = new Map(value.bindings.map((b) => [alias(b), b]));
  function bind(
    capability: Capability,
    input: ApplicationInput,
    resource: string,
    fields: Record<string, string> = {},
  ) {
    const binding = {
      capability: capability.name,
      version: capability.version,
      input: input.name,
      resource,
      fields,
    };
    const bindings = value.bindings.filter((b) => alias(b) !== alias(binding));
    if (resource) bindings.push(binding);
    onChange({ ...value, bindings });
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted-foreground">
          {value.requirements
            ? "Choose a resource and assign the fields expected by each capability."
            : "No named inputs. Applications can still discover provided resources."}
        </p>
        <Button variant="outline" onClick={() => setEditing(true)}>
          <FileJson />
          {value.requirements ? "Edit requirements" : "Import requirements"}
        </Button>
      </div>
      {value.requirements?.capabilities.map((c) => {
        const result = evaluation?.capabilities.find(
          (s) => s.capability === c.name,
        );
        return (
          <section className="rounded-lg border divide-y" key={c.name}>
            <header className="flex flex-wrap items-center gap-2 p-3">
              <h3 className="font-medium">{c.title}</h3>
              <span className="text-muted-foreground">v{c.version}</span>
              <Badge variant={result?.ready ? "default" : "secondary"}>
                {!result ? "Checking…" : result.ready ? "Ready" : "Incomplete"}
              </Badge>
            </header>
            {c.inputs.map((input) => {
              const id = c.name + "." + input.name + "@" + c.version;
              const binding = selected.get(id);
              const fields = (binding?.fields ?? {}) as Record<string, string>;
              const state = result?.inputs.find((i) => i.input === input.name);
              const candidates = resources.filter((r) => r.kind === input.kind);
              const resource = candidates.find(
                (r) => r.name === binding?.resource,
              );
              const required = Object.entries(input.fields ?? {}) as [
                string,
                InputField,
              ][];
              const open = expanded === id;
              return (
                <div key={id} className="p-3 space-y-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="mr-auto">
                      <div className="flex items-center gap-2">
                        <code>{input.name}</code>
                        <span className="text-muted-foreground">
                          {labels[input.kind]} ·{" "}
                          {input.required === false ? "Optional" : "Required"}
                        </span>
                      </div>
                      <p className="text-muted-foreground text-xs mt-1">{id}</p>
                    </div>
                    <span>{binding?.resource}</span>
                    {state && (
                      <Badge
                        variant={
                          state.status === "incompatible"
                            ? "destructive"
                            : "outline"
                        }
                      >
                        {state.status === "optional"
                          ? "Unassigned"
                          : state.status}
                      </Badge>
                    )}
                    <Button
                      variant="outline"
                      size="sm"
                      aria-expanded={open}
                      aria-label={(open ? "Close " : "Map ") + id}
                      onClick={() => setExpanded(open ? "" : id)}
                    >
                      {open ? "Close" : binding ? "Edit mapping" : "Map input"}
                    </Button>
                  </div>
                  {open && (
                    <>
                      <p>{input.description}</p>
                      {input.max_source_age_seconds != null && (
                        <p>Readiness checks allow a source age of up to {input.max_source_age_seconds} seconds.</p>
                      )}
                      <p className="text-muted-foreground">
                        {input.interface ??
                          (input.kind === "link"
                            ? input.source +
                              " → " +
                              input.target +
                              " · " +
                              input.cardinality
                            : "Key · " + input.key?.join(", "))}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <NativeSelect
                          aria-label={"Resource for " + input.name}
                          value={binding?.resource ?? ""}
                          onChange={(e) => bind(c, input, e.target.value)}
                        >
                          <option value="">
                            Choose a {labels[input.kind].toLowerCase()}
                          </option>
                          {binding && !resource && (
                            <option disabled value={binding.resource}>
                              {binding.resource} · Unavailable
                            </option>
                          )}
                          {candidates.map((r) => (
                            <option
                              value={r.name}
                              key={r.name}
                              disabled={!provided.has(key(r))}
                            >
                              {[
                                r.name,
                                r.interfaces?.length
                                  ? r.interfaces.join(", ")
                                  : r.interface,
                                r.source && r.source + " → " + r.target,
                                r.cardinality,
                                !provided.has(key(r)) && "Not provided",
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </option>
                          ))}
                        </NativeSelect>
                        {resource && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() =>
                              setPreview({
                                resource,
                                fields:
                                  state?.status === "bound" &&
                                  input.kind !== "link"
                                    ? fields
                                    : undefined,
                              })
                            }
                          >
                            <Eye />
                            {state?.status === "bound" && input.kind !== "link"
                              ? "Preview mapping"
                              : "Preview resource"}
                          </Button>
                        )}
                        {binding && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => bind(c, input, "")}
                          >
                            <Unlink />
                            Unbind
                          </Button>
                        )}
                      </div>
                      {!candidates.length ? (
                        <p>
                          No published {labels[input.kind].toLowerCase()} is
                          available.
                        </p>
                      ) : (
                        !resource && (
                          <p className="text-muted-foreground">
                            Provide a resource in Resources to make it
                            selectable here.
                          </p>
                        )
                      )}
                      {required.map(([name, field]) => (
                        <div
                          key={name}
                          className="grid gap-2 sm:grid-cols-2 items-center"
                        >
                          <div>
                            <code>{name}</code>
                            <div className="text-xs text-muted-foreground">
                              {describe(field)}
                            </div>
                          </div>
                          <NativeSelect
                            className="w-full min-w-0"
                            aria-label={"Field for " + name}
                            value={fields[name] ?? ""}
                            disabled={!resource}
                            onChange={(e) => {
                              if (!resource) return;
                              const next = { ...fields };
                              if (e.target.value) next[name] = e.target.value;
                              else delete next[name];
                              bind(c, input, resource.name, next);
                            }}
                          >
                            <option value="">Choose a field</option>
                            {Object.entries(resource?.columns ?? {}).map(
                              ([column, metadata]) => (
                                <option key={column} value={column}>
                                  {column} · {describe(metadata)}
                                </option>
                              ),
                            )}
                          </NativeSelect>
                        </div>
                      ))}
                      <p className="text-xs text-muted-foreground">
                        Use Pipelines for joins, conversions or derived values.
                      </p>
                    </>
                  )}
                  {!!state?.issues.length && (
                    <ul role="alert" className="text-destructive text-sm">
                      {state.issues.map((issue) => (
                        <li key={issue}>{issue}</li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </section>
        );
      })}
      {editing && (
        <RequirementsDialog
          value={value}
          onChange={onChange}
          close={() => setEditing(false)}
        />
      )}
      {preview && (
        <PreviewDialog {...preview} close={() => setPreview(undefined)} />
      )}
    </div>
  );
}
