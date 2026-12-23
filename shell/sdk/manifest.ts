import type { ProductDefinition } from "./index.ts";

interface Chunk {
  file: string;
  css?: string[];
  imports?: string[];
}

/** Resolve static dependencies only. Each lazy page has its own preload set. */
export function releaseManifest(
  product: ProductDefinition,
  manifest: Record<string, Chunk>,
) {
  function graph(root: string) {
    const imports = new Set<string>();
    const styles = new Set<string>();
    function visit(key: string) {
      const chunk = manifest[key];
      if (!chunk) throw new Error("Missing Vite chunk for " + key);
      if (imports.has(chunk.file)) return;
      imports.add(chunk.file);
      for (const css of chunk.css ?? []) styles.add(css);
      for (const dependency of chunk.imports ?? []) visit(dependency);
    }
    visit(root);
    return { imports, styles };
  }

  const base = graph(product.entry);
  // Vite emits a single top-level stylesheet when CSS code splitting is disabled.
  if (manifest["style.css"]) base.styles.add(manifest["style.css"].file);
  const entry = manifest[product.entry].file;
  const routes = product.routes.map(({ page, ...route }) => {
    if (!page) return route;
    const extra = graph(page);
    return {
      ...route,
      imports: [...extra.imports].filter((file) => !base.imports.has(file)),
      styles: [...extra.styles].filter((file) => !base.styles.has(file)),
    };
  });
  return {
    id: product.id,
    version: product.version,
    sdk: 1,
    entry,
    imports: [...base.imports].filter((file) => file !== entry),
    styles: [...base.styles],
    routes,
  };
}
