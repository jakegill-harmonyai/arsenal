import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Boxes, Copy, GitFork, Pencil, Plus, Search } from "lucide-react";
import { useRegistrar } from "@/api/registrar";
import type { ApplicationRead, ContractRead } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableHead,
  TableHeader,
  TableRow,
  TableCell,
} from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Registration, originLabel } from "./Registration";
import { Contract } from "./Contract";

type Host = {
  location: URL;
  basePath: string;
  navigate: (path: string) => void;
  setDirty: (dirty: boolean) => void;
};
export function App({ location, basePath, navigate, setDirty }: Host) {
  const api = useRegistrar();
  const id = location.searchParams.get("application");
  const tab =
    location.searchParams.get("tab") === "contract" ? "contract" : "overview";
  const apps = useQuery({
    queryKey: ["applications"],
    queryFn: api.applications,
  });
  const contracts = useQuery({
    queryKey: ["contracts"],
    queryFn: api.contracts,
    enabled: !id && !!apps.data?.length,
  });
  const [dialog, setDialog] = useState<"register" | "edit" | "fork" | null>(
    null,
  );
  const [search, setSearch] = useState("");
  const current = apps.data?.find((a) => a.id === id);
  function open(application?: string, contract = false) {
    setDialog(null);
    navigate(
      basePath +
        (application
          ? "?application=" + application + (contract ? "&tab=contract" : "")
          : ""),
    );
  }
  if (apps.isPending)
    return <main className="p-6 text-sm">Loading applications…</main>;
  if (apps.error)
    return (
      <main className="p-6 text-sm" role="alert">
        {apps.error.message}{" "}
        <Button variant="outline" onClick={() => apps.refetch()}>
          Retry
        </Button>
      </main>
    );
  const byId = new Map(contracts.data?.map((c) => [c.application_id, c]));
  const query = search.trim().toLowerCase();
  const matches = apps.data.filter((a) => {
    const contract = byId.get(a.id);
    const shared = contract?.resources.filter((r) => r.provided).map((r) => r.name) ?? [];
    const inputs = contract?.requirements?.capabilities.flatMap((c) => [
      c.title, c.name, ...c.inputs.map((i) => i.name),
    ]) ?? [];
    return [a.name, a.owner, a.product, a.parent_product, ...shared, ...inputs].some(
      (value) => value?.toLowerCase().includes(query),
    );
  });
  return (
    <main className="mx-auto w-full max-w-6xl space-y-6 p-4 text-sm md:p-8">
      {dialog && (
        <Registration
          applications={apps.data}
          parent={dialog === "fork" ? current : undefined}
          current={dialog === "edit" ? current : undefined}
          close={() => setDialog(null)}
          saved={(id) => open(id)}
        />
      )}
      {!id ? (
        <>
          <header className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm text-muted-foreground mb-1">
                Registrar
              </p>
              <h1 className="text-2xl font-semibold tracking-tight">
                Applications
              </h1>
            </div>
            <Button onClick={() => setDialog("register")}>
              <Plus />
              Register application
            </Button>
          </header>
          {apps.data.length === 0 ? (
            <section className="rounded-xl border border-dashed py-16 text-center px-4">
              <Boxes className="mx-auto mb-3 size-7 text-muted-foreground" />
              <h2 className="font-medium">No registered applications</h2>
              <p className="text-muted-foreground mt-1">
                Start a new application, link an installation or register a
                customer fork.
              </p>
            </section>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="relative w-full max-w-sm">
                  <Search className="absolute left-2 top-2 size-4 text-muted-foreground" />
                  <Input
                    className="pl-8"
                    aria-label="Search applications"
                    placeholder="Search by name, owner or provided resource"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </div>
                <span className="text-xs text-muted-foreground">
                  {matches.length} of {apps.data.length} applications
                </span>
              </div>
              {contracts.error && (
                <p role="alert">
                  Contract information and resource search are unavailable.{" "}
                  <Button variant="link" onClick={() => contracts.refetch()}>
                    Retry
                  </Button>
                </p>
              )}
              <div className="rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      {[
                        "Application",
                        "Owner",
                        "Origin",
                        "Installation",
                        "Contract",
                      ].map((name) => (
                        <TableHead key={name}>{name}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {matches.map((a) => (
                      <TableRow key={a.id}>
                        <TableCell>
                          <Button
                            variant="link"
                            className="px-0 text-foreground"
                            onClick={() => open(a.id)}
                          >
                            {a.name}
                          </Button>
                        </TableCell>
                        <TableCell>{a.owner}</TableCell>
                        <TableCell>{originLabel[a.origin]}</TableCell>
                        <TableCell>
                          {a.product ? a.product + "@" + a.version : "Unlinked"}
                        </TableCell>
                        <TableCell>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => open(a.id, true)}
                          >
                            {contracts.error
                              ? "Unavailable"
                              : contracts.isPending
                                ? "Loading…"
                                : summary(byId.get(a.id))}
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))}
                    {matches.length === 0 && (
                      <TableRow>
                        <TableCell
                          colSpan={5}
                          className="text-center py-8 text-muted-foreground"
                        >
                          No matching applications
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </div>
            </>
          )}
        </>
      ) : (
        <>
          <Button variant="ghost" size="sm" onClick={() => open()}>
            <ArrowLeft />
            Applications
          </Button>
          {!current ? (
            <p role="alert">Registration unavailable.</p>
          ) : (
            <>
              <header className="flex flex-wrap items-center gap-3">
                <h1 className="text-2xl font-semibold tracking-tight break-words">
                  {current.name}
                </h1>
                <Badge variant="outline">{originLabel[current.origin]}</Badge>
              </header>
              <Tabs
                value={tab}
                onValueChange={(value) => open(id, value === "contract")}
              >
                <TabsList variant="line" aria-label="Application">
                  <TabsTrigger value="overview">Overview</TabsTrigger>
                  <TabsTrigger value="contract">Contract</TabsTrigger>
                </TabsList>
                <TabsContent value="overview" className="mt-4">
                  <Overview
                    key={id}
                    app={current}
                    edit={() => setDialog("edit")}
                    fork={() => setDialog("fork")}
                    contract={() => open(id, true)}
                  />
                </TabsContent>
                <TabsContent value="contract" className="mt-4">
                  <Contract
                    key={id}
                    application={current}
                    setDirty={setDirty}
                  />
                </TabsContent>
              </Tabs>
            </>
          )}
        </>
      )}
    </main>
  );
}

function summary(contract?: ContractRead | null) {
  return contract
    ? contract.resources.filter((r) => r.provided).length + " provided" +
      (contract.requirements ? " · " + contract.requirements.capabilities.reduce((n, c) => n + c.inputs.length, 0) + " inputs" : "")
    : "No Contract";
}

function ApplicationSetting({ id }: { id: string }) {
  const [message, setMessage] = useState("");
  const setting = "ONTOLOGY_APPLICATION_ID=" + id;
  return (
    <div className="space-y-2">
      <h3 className="font-medium">Ontology connection</h3>
      <p className="text-muted-foreground">Set this alongside ONTOLOGY_URL in the application backend.</p>
      <div className="flex flex-wrap items-center gap-2">
        <code className="select-all break-all text-xs">{setting}</code>
        <Button variant="outline" size="sm" onClick={async () => {
          try {
            await navigator.clipboard.writeText(setting);
            setMessage("Copied");
          } catch {
            setMessage("Select the setting to copy it manually.");
          }
        }}>
          <Copy />Copy setting
        </Button>
        <span role="status" className="text-muted-foreground">{message}</span>
      </div>
    </div>
  );
}

function Overview({
  app,
  edit,
  fork,
  contract,
}: {
  app: ApplicationRead;
  edit: () => void;
  fork: () => void;
  contract: () => void;
}) {
  const api = useRegistrar();
  const saved = useQuery({
    queryKey: ["contract", app.id],
    queryFn: () => api.contract(app.id),
  });
  const fields = [
    ["Purpose", app.purpose],
    ["Owner", app.owner],
    ["Instance ID", app.id],
    [
      "Installation",
      app.product ? app.product + "@" + app.version + " (manual)" : "Unlinked",
    ],
  ];
  if (app.parent_product)
    fields.push(["Forked from", app.parent_product + "@" + app.parent_version]);
  return (
    <section className="max-w-3xl space-y-5">
      <div className="flex flex-wrap justify-between gap-2">
        <h2 className="text-base font-medium">Registration</h2>
        <div className="flex gap-2">
          {app.product && (
            <Button variant="outline" onClick={fork}>
              <GitFork />
              Fork
            </Button>
          )}
          <Button variant="outline" onClick={edit}>
            <Pencil />
            Edit registration
          </Button>
        </div>
      </div>
      <dl className="divide-y border-y">
        {fields.map(([label, value]) => (
          <div className="grid gap-1 py-3 sm:grid-cols-[10rem_1fr]" key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="break-words">{value}</dd>
          </div>
        ))}
      </dl>
      <ApplicationSetting key={app.id} id={app.id} />
      <div className="flex items-center gap-3">
        <h2 className="font-medium">Contract</h2>
        <span className="text-muted-foreground">
          {saved.error
            ? "Unavailable"
            : saved.isPending
              ? "Loading…"
              : summary(saved.data)}
        </span>
        <Button variant="outline" className="ml-auto" onClick={contract}>
          Open Contract
        </Button>
      </div>
    </section>
  );
}
