/** Version 1. Import these types only. Each product owns its renderer. */
export interface ShellContext {
  readonly basePath: string;
  readonly apiBase: string;
  readonly location: URL;
  readonly signal: AbortSignal;
  navigate(to: string, options?: { replace?: boolean }): void;
  onLocationChange(listener: (location: URL) => void): () => void;
  setDirty(dirty: boolean): void;
}

export interface ProductModule {
  mount(container: HTMLElement, context: ShellContext): Promise<() => void>;
}

export interface ProductDefinition {
  id: string;
  version: string;
  entry: string;
  routes: {
    id: string;
    title: string;
    path: string;
    /** Also mount for nested URLs. The product resolves the rest of the path. */
    subpaths?: boolean;
    layout: "standard" | "fullscreen" | "viewer";
    page?: string;
  }[];
}
