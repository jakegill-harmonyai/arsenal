import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Copy, ArrowLeftRight } from "lucide-react";
import { useRegistrar } from "@/api/registrar";
import type { PublishedResource } from "@/api/generated";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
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

export function PreviewDialog({
  resource: r,
  fields: mapping,
  close,
}: {
  resource: PublishedResource;
  fields?: Record<string, string>;
  close: () => void;
}) {
  const api = useRegistrar();
  const [reverse, setReverse] = useState(false);
  const [ref, setRef] = useState("");
  const [input, setInput] = useState("");
  const [copy, setCopy] = useState("Copy request");
  const link = r.kind === "link";
  const request = { kind: r.kind, name: r.name, reverse, ref: ref || null };
  const result = useQuery({
    queryKey: ["preview", request],
    queryFn: () => api.preview(request),
    enabled: !link || !!ref,
    gcTime: 0,
  });
  const data = result.data;
  const fields = mapping
    ? Object.keys(mapping)
    : data?.rows.length
      ? Object.keys(data.rows[0])
      : r.fields;
  const from = reverse ? r.target : r.source;
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent className="sm:max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{r.name}</DialogTitle>
          <DialogDescription>
            Registrar preview · {r.pipeline} ·{" "}
            {mapping ? "Mapped fields" : "Full inventory"}
          </DialogDescription>
        </DialogHeader>
        {link && (
          <>
            <div className="flex flex-wrap gap-3 items-center">
              {from} → {reverse ? r.source : r.target}
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  setInput("");
                  setRef("");
                  setReverse(!reverse);
                  setCopy("Copy request");
                }}
              >
                <ArrowLeftRight />
                Reverse direction
              </Button>
            </div>
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                setRef(input.trim());
                setCopy("Copy request");
              }}
            >
              <Input
                aria-label={from + " reference"}
                placeholder={from + " reference"}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                required
              />
              <Button disabled={!input.trim()} type="submit">
                Follow link
              </Button>
            </form>
          </>
        )}
        {result.isFetching && <p>Reading publication…</p>}
        {result.error && (
          <p role="alert" className="text-destructive">
            {result.error.message}
          </p>
        )}
        {data && (
          <>
            <p className="text-muted-foreground">
              {data.truncated ? "First " : ""}
              {data.rows.length} rows{ref ? " for " + ref : ""}
            </p>
            <div className="min-w-0 max-h-72 overflow-auto rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow>
                    {fields.map((f) => (
                      <TableHead key={f}>{f}</TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.rows.map((row, i) => (
                    <TableRow key={i}>
                      {fields.map((f) => (
                        <TableCell key={f}>
                          {row[mapping?.[f] ?? f] == null
                            ? "—"
                            : String(row[mapping?.[f] ?? f])}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            {!mapping && (
              <div className="grid gap-2 min-w-0">
                <pre className="bg-muted text-xs rounded-md p-3 overflow-auto">
                  {data.example}
                </pre>
                <Button
                  className="justify-self-start"
                  size="sm"
                  variant="outline"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(data.example);
                      setCopy("Copied");
                    } catch {
                      setCopy("Select the request above to copy");
                    }
                  }}
                >
                  <Copy />
                  {copy}
                </Button>
              </div>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
