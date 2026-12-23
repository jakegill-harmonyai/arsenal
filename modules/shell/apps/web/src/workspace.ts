export interface Product {
	id: string;
	version: string;
	basePath: string;
	apiBase: string;
	entry: string;
	group: string;
	navigation: { route: string; label: string; icon?: string }[];
}

export interface Route {
	subpaths?: boolean;
	product: string;
	title: string;
	layout: "standard" | "fullscreen" | "viewer";
	styles: string[];
}

export interface Workspace {
	name: string;
	revision: string;
	home: string;
	products: Product[];
	routes: Record<string, Route>;
}

export const workspace: Workspace = JSON.parse(document.getElementById("workspace")!.textContent!);

// Match the document selected by the host without fetching a route table.
// Keep the full URL for the product while the sidebar follows the owning route.
export function routePath(pathname: string) {
	if (workspace.routes[pathname] || pathname.includes("%") || pathname.includes("//")) return pathname;
	let end = pathname.lastIndexOf("/");
	while (end > 0) {
		const prefix = pathname.slice(0, end);
		if (workspace.routes[prefix]?.subpaths) return prefix;
		end = prefix.lastIndexOf("/");
	}
	return pathname;
}

let position = history.state?.position ?? 0;
const initial = location.pathname === "/" ? workspace.home + location.search + location.hash : location.href;
history.replaceState({ position }, "", initial);

let dirty = false;

function preventUnload(event: BeforeUnloadEvent) {
	event.preventDefault();
	event.returnValue = true;
}

export function setDirty(value: boolean) {
	dirty = value;
	if (dirty) window.addEventListener("beforeunload", preventUnload);
	else window.removeEventListener("beforeunload", preventUnload);
}

function mayLeave() {
	if (dirty && !window.confirm("Discard unsaved changes?")) return false;
	setDirty(false);
	return true;
}

// Back and Forward have moved the cursor already. Restore it without rewriting the previous entry.
window.addEventListener(
	"popstate",
	(event) => {
		const next = event.state?.position;
		if (!Number.isInteger(next) || next === position) return;
		if (!mayLeave()) {
			event.stopImmediatePropagation();
			history.go(position - next);
			return;
		}
		position = next;
	},
	{ capture: true },
);

export function navigate(to: string, { replace = false } = {}) {
	const url = new URL(to, location.href);
	if (url.origin !== location.origin || !workspace.routes[routePath(url.pathname)]) {
		throw new Error("Unknown workspace route");
	}
	if (url.href === location.href || !mayLeave()) return;
	if (replace) history.replaceState({ position }, "", url);
	else history.pushState({ position: ++position }, "", url);
}
