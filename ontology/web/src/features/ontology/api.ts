import { getBinding, getDraft, getRun, type DatasetRead } from "@/api/generated";
import type { Scope } from "./mapping";

export function message(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (typeof error === "object" && error && "detail" in error) {
    if (Array.isArray(error.detail))
      return error.detail.map((d) => [d.loc?.join("."), d.msg].filter(Boolean).join(" · ")).join(", ");
    return String(error.detail);
  }
  return typeof error === "string" && error.length < 400
    ? error
    : "Could not reach the ontology service. Check the API and try again.";
}

// Resolve both sides of the graph from the exact publication listed in the catalog.
export async function loadGraph(path: Scope, published: DatasetRead | undefined, signal: AbortSignal) {
  if (published) {
    const [binding, run] = await Promise.all([
      getBinding({ path: { binding_id: published.binding_id }, signal, throwOnError: true }),
      getRun({ path: { run_id: published.run_id }, signal, throwOnError: true }),
    ]);
    return { sources: binding.data.sources, run: run.data };
  }
  const result = await getDraft({ path, signal });
  if (result.response?.status !== 404 && !result.data) throw new Error(message(result.error));
  return { sources: result.data?.sources ?? {}, run: null };
}
export type GraphData = Awaited<ReturnType<typeof loadGraph>>;
