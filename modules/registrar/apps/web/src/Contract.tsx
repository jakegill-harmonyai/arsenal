import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, Plus, RefreshCw } from "lucide-react";
import { useRegistrar } from "@/api/registrar";
import type {
  ApplicationRead,
  ContractRead,
  ContractResource,
  PublishedResource,
} from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableHead,
  TableHeader,
  TableRow,
  TableCell,
} from "@/components/ui/table";
import { choose, changes, issues, key, labels } from "./choices";
import { PreviewDialog } from "./PreviewDialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Inputs } from "./Inputs";
import { mapping, mappingChanges } from "./mapping";

type Props = {
  application: ApplicationRead;
  setDirty: (dirty: boolean) => void;
};

export function Contract({ application, setDirty }: Props) {
  const api = useRegistrar();
  const id = application.id;
  const saved = useQuery({
    queryKey: ["contract", id],
    queryFn: () => api.contract(id),
  });
  const resources = useQuery({
    queryKey: ["resources"],
    queryFn: api.resources,
  });
  function reload() {
    void saved.refetch();
    void resources.refetch();
  }
  const error = saved.error ?? resources.error;
  if (error)
    return (
      <section role="alert">
        {error.message}{" "}
        <Button variant="outline" onClick={reload}>
          Retry
        </Button>
      </section>
    );
  if (saved.data === undefined || !resources.data)
    return <p>Loading Contract…</p>;
  return (
    <Editor
      key={saved.data?.revision ?? 0}
      application={application}
      setDirty={setDirty}
      saved={saved.data}
      resources={resources.data}
      reload={reload}
    />
  );
}

function Editor({
  application,
  setDirty,
  saved,
  resources,
  reload,
}: Props & {
  saved: ContractRead | null;
  resources: PublishedResource[];
  reload: () => void;
}) {
  const api = useRegistrar();
  const cache = useQueryClient();
  const [draft, setDraft] = useState<ContractResource[]>(
    saved?.resources ?? [],
  );
  const [search, setSearch] = useState("");
  const [review, setReview] = useState(false);
  const [preview, setPreview] = useState<PublishedResource | null>(null);
  const selected = new Map(draft.map((r) => [key(r), r.provided]));
  const diff = changes(saved?.resources ?? [], draft);
  const { unavailable, changed, endpoints } = issues(draft, resources);
  const [inputs, setInputs] = useState(() => mapping(saved));
  const inputChanges = mappingChanges(mapping(saved), inputs);
  const body = { revision: saved?.revision ?? 0, resources: draft, ...inputs };
  const evaluation = useQuery({
    queryKey: ["input-evaluation", application.id, body, resources],
    queryFn: () => api.evaluate(body),
    enabled: !!inputs.requirements,
    retry: false,
    gcTime: 0,
  });
  const incompatible = evaluation.data?.capabilities.some((c) =>
    c.inputs.some((i) => i.status === "incompatible"),
  );
  const valid =
    !unavailable.length &&
    !changed.length &&
    !endpoints.length &&
    (!inputs.requirements || (evaluation.isSuccess && !incompatible));
  const count = diff.length + inputChanges.length;
  const dirty = count > 0;
  useEffect(() => {
    setDirty(dirty);
    return () => setDirty(false);
  }, [dirty, setDirty]);
  const save = useMutation({
    mutationFn: () => api.save(application.id, body),
    onSuccess: (result) => {
      cache.setQueryData(["contract", application.id], result);
      void cache.invalidateQueries({ queryKey: ["contracts"] });
    },
  });
  const filtered = resources.filter((r) =>
    [r.name, labels[r.kind], r.source, r.target, r.pipeline].some((v) =>
      v?.toLowerCase().includes(search.trim().toLowerCase()),
    ),
  );
  return (
    <section className="space-y-4">
      <header className="flex flex-wrap gap-3 items-center justify-between">
        <div>
          <h2 className="font-medium text-base">Ontology Contract</h2>
          <p className="text-muted-foreground mt-1">
            {saved ? "Revision " + saved.revision : "No saved Contract"} ·{" "}
            {draft.filter((r) => r.provided).length} provided ·{" "}
            {draft.filter((r) => !r.provided).length} excluded
          </p>
        </div>
        <div className="flex gap-2">
          {dirty ? (
            <Button
              variant="outline"
              onClick={() => {
                setDraft(saved?.resources ?? []);
                setInputs(mapping(saved));
              }}
            >
              Discard changes
            </Button>
          ) : (
            <Button variant="outline" onClick={reload}>
              <RefreshCw />
              Refresh
            </Button>
          )}
          <Button
            disabled={!valid || (!dirty && !!saved)}
            onClick={() => {
              save.reset();
              setReview(true);
            }}
          >
            Review changes
          </Button>
        </div>
      </header>
      {evaluation.error && (
        <p role="alert">
          {evaluation.error.message}{" "}
          <Button variant="outline" onClick={() => void evaluation.refetch()}>
            Retry
          </Button>
        </p>
      )}
      {incompatible && (
        <p role="alert" className="text-destructive">
          Fix or remove incompatible assignments in Inputs before saving.
        </p>
      )}
      <Tabs defaultValue={saved?.requirements ? "inputs" : "resources"}>
        <TabsList aria-label="Contract sections">
          <TabsTrigger value="inputs">Inputs</TabsTrigger>
          <TabsTrigger value="resources">Resources</TabsTrigger>
        </TabsList>
        <TabsContent value="inputs" className="mt-2">
          <Inputs
            value={inputs}
            onChange={setInputs}
            resources={resources}
            choices={draft}
            evaluation={evaluation.data}
          />
        </TabsContent>
        <TabsContent value="resources" className="space-y-4 mt-2">
          <p className="text-muted-foreground">
            Preview any published resource. Connected applications receive the
            provided resources on their next read.
          </p>
          {changed.map((r) => (
            <div
              role="alert"
              key={key(r)}
              className="flex flex-wrap items-center gap-2"
            >
              <span>
                Review the current definition of {r.name} before providing it
                again.
              </span>
              <Button variant="outline" size="sm" onClick={() => setPreview(r)}>
                Preview {r.name}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setDraft(choose(draft, r, true))}
              >
                Use current definition
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setDraft(choose(draft, r, false))}
              >
                Exclude
              </Button>
            </div>
          ))}
          {unavailable.map((c) => (
            <div role="alert" className="flex items-center gap-2" key={key(c)}>
              {labels[c.kind]} {c.name} is no longer available.
              <Button
                size="sm"
                variant="outline"
                onClick={() => setDraft(choose(draft, c, null))}
              >
                Remove
              </Button>
            </div>
          ))}
          {endpoints.length > 0 && (
            <div role="alert" className="flex gap-2 items-center flex-wrap">
              Selected links require these object types
              {endpoints.map((name) => (
                <Button
                  variant="outline"
                  size="sm"
                  key={name}
                  onClick={() =>
                    setDraft(
                      choose(
                        draft,
                        resources.find(
                          (r) => r.kind === "object" && r.name === name,
                        ) ?? { kind: "object", name },
                        true,
                      ),
                    )
                  }
                >
                  <Plus />
                  Provide {name}
                </Button>
              ))}
            </div>
          )}
          <Input
            className="max-w-sm"
            aria-label="Search resources"
            placeholder="Search resources or types"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <div className="rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Resource</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Preview</TableHead>
                  <TableHead className="text-right">Selection</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filtered.map((r) => {
                  const provided = selected.get(key(r));
                  return (
                    <TableRow key={key(r)}>
                      <TableCell className="font-medium">
                        {r.name}
                        <div className="text-xs text-muted-foreground font-normal">
                          {r.kind === "link"
                            ? r.source + " → " + r.target
                            : r.fields.length + " fields"}
                        </div>
                      </TableCell>
                      <TableCell>{labels[r.kind]}</TableCell>
                      <TableCell>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={"Preview " + r.name}
                          onClick={() => setPreview(r)}
                        >
                          <Eye />
                          Preview
                        </Button>
                      </TableCell>
                      <TableCell>
                        <div className="flex justify-end gap-1">
                          {[true, false].map((choice) => {
                            const label = choice ? "Provide" : "Exclude";
                            return (
                              <Button
                                size="sm"
                                variant={
                                  provided === choice ? "default" : "outline"
                                }
                                aria-label={label + " " + r.name}
                                aria-pressed={provided === choice}
                                key={label}
                                onClick={() =>
                                  setDraft(
                                    choose(
                                      draft,
                                      r,
                                      provided === choice ? null : choice,
                                    ),
                                  )
                                }
                              >
                                {provided === choice
                                  ? choice
                                    ? "Provided"
                                    : "Excluded"
                                  : label}
                              </Button>
                            );
                          })}
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
                {!filtered.length && (
                  <TableRow>
                    <TableCell colSpan={4} className="text-center py-8">
                      {resources.length
                        ? "No matching resources"
                        : "No published resources yet."}
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </div>
        </TabsContent>
      </Tabs>
      {preview && (
        <PreviewDialog resource={preview} close={() => setPreview(null)} />
      )}
      <Dialog
        open={review}
        onOpenChange={(open) => {
          if (!save.isPending) setReview(open);
        }}
      >
        <DialogContent className="overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Review Contract</DialogTitle>
            <DialogDescription>
              {application.name} ·{" "}
              {count
                ? count + (count === 1 ? " change" : " changes")
                : "Save an empty selection"}
            </DialogDescription>
          </DialogHeader>
          <ul className="divide-y">
            {inputChanges.map((change) => (
              <li key={change} className="py-2 break-words">
                {change}
              </li>
            ))}
            {diff.map((change) => (
              <li
                key={key(change.resource)}
                className="flex flex-wrap justify-between gap-2 py-2"
              >
                <span>{change.resource.name}</span>
                <span className="text-muted-foreground">
                  {change.from} → {change.to}
                </span>
              </li>
            ))}
          </ul>
          {evaluation.data?.capabilities.map((c) => (
            <p key={c.capability}>
              {c.capability} v{c.version} ·{" "}
              {c.ready
                ? "Ready"
                : "Incomplete. Required inputs are missing and mapped reads will be unavailable."}
            </p>
          ))}
          {save.error && (
            <p className="text-destructive" role="alert">
              {save.error.message}
            </p>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={save.isPending}
              onClick={() => setReview(false)}
            >
              Back
            </Button>
            {save.error && (
              <Button
                variant="outline"
                onClick={() => {
                  setReview(false);
                  reload();
                }}
              >
                Reload saved version
              </Button>
            )}
            <Button
              disabled={!valid || save.isPending}
              onClick={() => save.mutate()}
            >
              Save Contract
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
