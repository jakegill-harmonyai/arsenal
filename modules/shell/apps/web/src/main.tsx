import { useEffect, useState, type MouseEvent } from "react";
import { createRoot } from "react-dom/client";
import {
	ArrowLeft,
	Boxes,
	ChartNoAxesCombined,
	ChevronRight,
	ClipboardCheck,
	FileText,
	Layers,
	LayoutGrid,
	PanelLeft,
	RotateCw,
	ShoppingBasket,
	Workflow,
	type LucideIcon,
} from "lucide-react";

import { Button } from "./components/ui/button";
import { Spinner } from "./components/ui/spinner";
import { run, type Status } from "./lifecycle";
import { navigate, routePath, workspace } from "./workspace";
import "./index.css";

const icons = new Map<string, LucideIcon>(
	Object.entries({
		Boxes,
		ChartNoAxesCombined,
		ClipboardCheck,
		FileText,
		LayoutGrid,
		Layers,
		ShoppingBasket,
		Workflow,
	}),
);

// The workspace controls live in a shadow tree. The active product stays
// in the document so its root styles, dialogs and print views agree.
const outlet = document.getElementById("shell")!;

function Shell() {
	const [path, setPath] = useState(() => routePath(location.pathname));
	const [status, setStatus] = useState<Status>("loading");
	const [visible, setVisible] = useState(() => matchMedia("(min-width: 768px)").matches);
	const route = workspace.routes[path];
	const standard = route.layout === "standard";

	useEffect(() => {
		run(outlet, setStatus, () => setPath(routePath(location.pathname)));
	}, []);

	function follow(event: MouseEvent<HTMLAnchorElement>) {
		if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
		event.preventDefault();
		if (matchMedia("(max-width: 767px)").matches) setVisible(false);
		navigate(event.currentTarget.href);
	}

	return (
		<div className="flex min-h-dvh flex-col md:flex-row">
			{standard && visible && (
				<aside
					id="sidebar"
					className="shell-ui shrink-0 border-b bg-sidebar text-sidebar-foreground md:w-60 md:border-r md:border-b-0"
				>
					<a href={workspace.home} onClick={follow} className="flex h-14 items-center gap-2 px-5 text-sm font-semibold">
						<Layers className="size-5 shrink-0" />
						<span className="truncate">{workspace.name}</span>
					</a>
					<nav aria-label="Workspace" className="flex flex-col gap-5 p-3">
						{workspace.products
							.filter((p) => p.navigation.length)
							.map((p) => (
								<div key={p.id} className="grid gap-1">
									{p.group && <div className="px-2 py-1 text-xs font-medium text-muted-foreground">{p.group}</div>}
									{p.navigation.map((link) => {
										const Icon = icons.get(link.icon ?? "") ?? LayoutGrid;
										const active = link.route === path;
										return (
											<Button
												key={link.route}
												variant={active ? "secondary" : "ghost"}
												className="justify-start"
												asChild
											>
												<a href={link.route} aria-current={active ? "page" : undefined} onClick={follow}>
													<Icon data-icon="inline-start" />
													{link.label}
												</a>
											</Button>
										);
									})}
								</div>
							))}
					</nav>
				</aside>
			)}
			<div className="min-w-0 flex-1">
				{route.layout !== "viewer" && (
					<header className="shell-ui flex h-14 items-center gap-3 border-b px-4 text-sm">
						{standard ? (
							<Button
								variant="ghost"
								size="icon"
								aria-label="Toggle sidebar"
								aria-expanded={visible}
								onClick={() => setVisible(!visible)}
							>
								<PanelLeft />
							</Button>
						) : (
							<Button variant="ghost" asChild>
								<a href={workspace.home} onClick={follow}>
									<ArrowLeft />
									{workspace.name}
								</a>
							</Button>
						)}
						<ChevronRight className="size-3 text-muted-foreground" />
						<span className="truncate font-medium">{route.title}</span>
					</header>
				)}
				<main aria-busy={status === "loading"}>
					{status === "loading" && <Spinner className="shell-ui m-6" />}
					{status === "failed" && (
						<div role="alert" className="shell-ui flex flex-col items-start gap-3 p-6">
							<p>Couldn’t open {route.title}.</p>
							<div className="flex gap-2">
								<Button variant="outline" onClick={() => location.reload()}>
									<RotateCw />
									Retry
								</Button>
								{path !== workspace.home && (
									<Button variant="ghost" asChild>
										<a href={workspace.home} onClick={follow}>
											Go home
										</a>
									</Button>
								)}
							</div>
						</div>
					)}
					<slot className={standard ? "standard" : undefined} />
				</main>
			</div>
		</div>
	);
}

createRoot(outlet.shadowRoot!.getElementById("chrome")!).render(<Shell />);
