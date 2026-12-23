import { createRoot } from "react-dom/client";
import type { ProductModule } from "../../../../shell/apps/sdk";
import { mountRegistrar } from "@/workspace";

export const mount: ProductModule["mount"] = async (container, shell) => {
  const root = createRoot(container);
  const render = mountRegistrar(
    root,
    shell.apiBase,
    shell.basePath,
    shell.navigate,
    shell.setDirty,
    shell.signal,
  );
  render(shell.location);
  const unsubscribe = shell.onLocationChange(render);
  return () => {
    unsubscribe();
    root.unmount();
    shell.setDirty(false);
  };
};
