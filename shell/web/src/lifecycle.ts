import { registerApplication, start } from "single-spa";
import type { ProductModule, ShellContext } from "../../sdk";
import { navigate, routePath, setDirty, workspace, type Product } from "./workspace";

export type Status = "loading" | "mounted" | "failed";

/** Manage only links owned by the shell. The active page is linked in the initial HTML. */
function applyStyles(styles: string[], mount?: AbortSignal) {
	const loading: Promise<void>[] = [];
	const missing = new Set(styles);
	for (const link of document.querySelectorAll<HTMLLinkElement>("link[data-product-style]")) {
		// Server-rendered sheets normally finish before module execution.
		// Retry a failed link on mount instead of accepting an unstyled page.
		if ((mount && !link.sheet) || !missing.delete(link.getAttribute("href")!)) link.remove();
	}
	for (const href of missing) {
		const link = document.createElement("link");
		link.rel = "stylesheet";
		link.href = href;
		link.dataset.productStyle = "";
		if (mount) {
			loading.push(
				new Promise<void>((resolve, reject) => {
					link.onload = () => resolve();
					link.onerror = () => reject(new Error("Could not load " + href));
					mount.addEventListener("abort", () => resolve(), { once: true });
				}),
			);
		}
		document.head.append(link);
	}
	return loading;
}

function begin(product: Product, outlet: HTMLElement, update: (state: Status) => void) {
	const controller = new AbortController();
	const { signal } = controller;
	const container = document.createElement("div");
	container.dataset.product = product.id;
	outlet.replaceChildren(container);
	const listeners = new Set<(url: URL) => void>();
	let dispose: (() => void) | undefined;
	let current = location.href;

	const context: ShellContext = {
		basePath: product.basePath,
		apiBase: product.apiBase,
		signal,
		get location() {
			return new URL(current);
		},
		navigate(to, options) {
			if (!signal.aborted) navigate(to, options);
		},
		onLocationChange(listener) {
			listeners.add(listener);
			return () => listeners.delete(listener);
		},
		setDirty(value) {
			if (!signal.aborted) setDirty(value);
		},
	};

	window.addEventListener(
		"single-spa:routing-event",
		() => {
			if (current === location.href) return;
			current = location.href;
			for (const listener of listeners) listener(new URL(current));
		},
		{ signal },
	);

	async function load() {
		update("loading");
		// Start both requests together. Products may measure theme values on first render.
		const route = workspace.routes[routePath(location.pathname)];
		const entry: Promise<ProductModule> = import(/* @vite-ignore */ product.entry);
		const [module] = await Promise.all([entry, ...applyStyles(route.styles, signal)]);
		if (signal.aborted) return;
		const cleanup = await module.mount(container, context);
		if (typeof cleanup !== "function") throw new Error("Product did not return cleanup");
		if (signal.aborted) return cleanup();
		dispose = cleanup;
		update("mounted");
	}

	// Native imports cannot be canceled. Navigation must remain usable while one is pending.
	void load().catch((error) => {
		if (signal.aborted) return;
		console.error("Product failed to mount", product.id, error);
		container.remove();
		setDirty(false);
		controller.abort();
		update("failed");
	});

	return () => {
		controller.abort();
		listeners.clear();
		container.remove();
		try {
			dispose?.();
		} catch (error) {
			console.error("Product cleanup failed", product.id, error);
		}
	};
}

export function run(outlet: HTMLElement, update: (state: Status) => void, onRoute: () => void) {
	for (const product of workspace.products) {
		let cleanup: (() => void) | undefined;
		registerApplication({
			name: product.id,
			activeWhen: ({ pathname }) => workspace.routes[routePath(pathname)]?.product === product.id,
			app: {
				bootstrap: async () => {},
				mount: async () => {
					cleanup = begin(product, outlet, update);
				},
				unmount: async () => {
					cleanup?.();
					cleanup = undefined;
				},
			},
		});
	}
	window.addEventListener("single-spa:routing-event", () => {
		const route = workspace.routes[routePath(location.pathname)];
		applyStyles(route.styles);
		document.title = route.title + " · " + workspace.name;
		onRoute();
	});
	start({ urlRerouteOnly: true });
}
