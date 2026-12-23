import "@/index.css";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ProductModule } from "../../../../shell/apps/sdk";
import { client } from "@/api/generated/client.gen";
import { App } from "@/features/ontology/App";

export const mount: ProductModule["mount"] = async (container, shell) => {
  const root = createRoot(container);
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  client.setConfig({
    baseUrl: shell.apiBase,
    fetch: (input, init) => {
      const signal = init?.signal ?? (input instanceof Request ? input.signal : undefined);
      return fetch(input, { ...init, signal: signal ? AbortSignal.any([signal, shell.signal]) : shell.signal });
    },
  });

  function render(location: URL) {
    root.render(
      <QueryClientProvider client={queries}>
        <App host={{ location, basePath: shell.basePath, navigate: shell.navigate }} />
      </QueryClientProvider>,
    );
  }
  render(shell.location);
  const unsubscribe = shell.onLocationChange(render);
  return () => {
    unsubscribe();
    root.unmount();
    queries.clear();
  };
};
