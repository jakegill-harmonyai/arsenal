import "./index.css";
import type { Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RegistrarContext, createRegistrar } from "./api/registrar";
import { App } from "./App";

export function mountRegistrar(
  root: Root,
  apiBase: string,
  basePath: string,
  navigate: (path: string) => void,
  setDirty: (dirty: boolean) => void,
  signal?: AbortSignal,
) {
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  });
  const api = createRegistrar(apiBase, signal);
  signal?.addEventListener("abort", () => queries.clear(), { once: true });
  return (location: URL) =>
    root.render(
      <RegistrarContext.Provider value={api}>
        <QueryClientProvider client={queries}>
          <App
            location={location}
            navigate={navigate}
            basePath={basePath}
            setDirty={setDirty}
          />
        </QueryClientProvider>
      </RegistrarContext.Provider>,
    );
}
