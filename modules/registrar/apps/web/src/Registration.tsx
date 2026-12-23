import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ApplicationCreate, ApplicationRead } from "@/api/generated";
import { useRegistrar } from "@/api/registrar";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogHeader,
  DialogFooter,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";

export const originLabel = {
  custom: "New application",
  installed: "Installed application",
  fork: "Customer fork",
};
const help = {
  custom: "Register before writing code. You can link an installation later.",
  installed:
    "Enter the local application name and release from your installation.",
  fork: "Record the parent release. This creates a new identity with an empty Contract and leaves the original unchanged.",
};

type Props = {
  current?: ApplicationRead;
  parent?: ApplicationRead;
  close: () => void;
  saved: (id: string) => void;
  applications: ApplicationRead[];
};

export function Registration({
  current,
  parent,
  close,
  saved,
  applications,
}: Props) {
  const api = useRegistrar();
  const cache = useQueryClient();
  const [origin, setOrigin] = useState<ApplicationCreate["origin"]>(
    current?.origin ?? (parent ? "fork" : "custom"),
  );
  const [product, setProduct] = useState(current?.product ?? "");
  const linked =
    (current || origin === "installed") &&
    applications.find(
      (a) => a.product === product.trim() && a.id !== current?.id,
    );
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const text = (key: string) => String(form.get(key) ?? "").trim();
      const values = {
        name: text("name"),
        owner: text("owner"),
        purpose: text("purpose"),
        product: text("product") || null,
        version: text("version") || null,
      };
      if (current)
        return api.update(current.id, {
          ...values,
          revision: current.revision,
        });
      return api.create({
        ...values,
        origin,
        parent_product: text("parent_product") || null,
        parent_version: text("parent_version") || null,
      });
    },
    onSuccess: (row) => {
      cache.setQueryData<ApplicationRead[]>(["applications"], (old) =>
        [...(old ?? []).filter((a) => a.id !== row.id), row].sort((a, b) =>
          a.name.localeCompare(b.name),
        ),
      );
      saved(row.id);
    },
  });
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (linked || save.isPending) return;
    save.mutate(new FormData(e.currentTarget));
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) close();
      }}
    >
      <DialogContent className="sm:max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {current ? "Edit registration" : "Register application"}
          </DialogTitle>
          <DialogDescription>
            {current
              ? "Update the application details or local installation. Its ID and Contract stay the same."
              : help[origin]}
          </DialogDescription>
        </DialogHeader>
        {!current && !parent && (
          <Tabs
            value={origin}
            onValueChange={(v) => {
              setOrigin(v as ApplicationCreate["origin"]);
              save.reset();
            }}
          >
            <TabsList className="w-full" aria-label="Starting point">
              <TabsTrigger value="custom">New</TabsTrigger>
              <TabsTrigger value="installed">Installed</TabsTrigger>
              <TabsTrigger value="fork">Fork</TabsTrigger>
            </TabsList>
          </Tabs>
        )}
        <form className="grid gap-4" onSubmit={submit}>
          <label className="grid gap-1.5">
            Application name
            <Input
              name="name"
              required
              maxLength={150}
              defaultValue={current?.name}
              autoComplete="off"
            />
          </label>
          <label className="grid gap-1.5">
            Owner
            <Input
              name="owner"
              required
              maxLength={150}
              defaultValue={current?.owner}
            />
          </label>
          <label className="grid gap-1.5">
            Purpose
            <Input
              name="purpose"
              required
              maxLength={2000}
              defaultValue={current?.purpose}
            />
          </label>
          {!current && origin === "fork" && (
            <div className="grid grid-cols-2 gap-3">
              <label className="grid gap-1.5">
                Parent product
                <Input
                  name="parent_product"
                  required
                  defaultValue={parent?.product ?? ""}
                  placeholder="inspections"
                />
              </label>
              <label className="grid gap-1.5">
                Parent version
                <Input
                  name="parent_version"
                  required
                  defaultValue={parent?.version ?? ""}
                  placeholder="1.4.0"
                />
              </label>
            </div>
          )}
          {(current || origin === "installed") && (
            <>
              <div className="grid grid-cols-2 gap-3">
                <label className="grid gap-1.5">
                  Installation name
                  <Input
                    name="product"
                    value={product}
                    onChange={(e) => setProduct(e.target.value)}
                    required={!current}
                    placeholder="analytics"
                  />
                </label>
                <label className="grid gap-1.5">
                  Release version
                  <Input
                    name="version"
                    required={!current || !!product.trim()}
                    defaultValue={current?.version ?? ""}
                    placeholder="0.3.0"
                  />
                </label>
              </div>
              {current && (
                <p className="text-muted-foreground text-xs">
                  Clear both installation fields to unlink this registration.
                </p>
              )}
              {linked && (
                <div role="alert">
                  Already linked.{" "}
                  <Button
                    variant="link"
                    type="button"
                    onClick={() => saved(linked.id)}
                  >
                    Open {linked.name}
                  </Button>
                </div>
              )}
            </>
          )}
          {save.error && (
            <p role="alert" className="text-destructive">
              {save.error.message}
            </p>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              type="button"
              onClick={close}
              disabled={save.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!!linked || save.isPending}>
              {current ? "Save changes" : "Register"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
