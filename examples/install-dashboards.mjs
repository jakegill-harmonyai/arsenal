import { readFile, readdir } from "node:fs/promises";
import { inspectionDashboard } from "./inputs/dashboard.mjs";

const base = "http://127.0.0.1:" + (process.env.WORKSPACE_PORT ?? 5391);
const directory = new URL("./dashboards/", import.meta.url);

async function analytics(path, body) {
	const response = await fetch(base + "/products/analytics/api/analytics" + path, {
		method: body ? "POST" : "GET",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(body),
		signal: AbortSignal.timeout(30000),
	});
	if (!response.ok) throw new Error(path + " " + response.status + " " + (await response.text()).slice(0, 800));
	if (response.status !== 204) return response.json();
}

const existing = await analytics("/dashboards");
const dashboards = process.argv.includes("--mapped")
	? [await inspectionDashboard()]
	: await Promise.all((await readdir(directory)).filter(name => name.endsWith(".json")).sort()
		.map(async filename => JSON.parse(await readFile(new URL(filename, directory), "utf8"))));
for (const { elements, ...canvas } of dashboards) {
	if (existing.some((item) => item.title === canvas.title)) {
		console.log("Preserving", canvas.title);
		continue;
	}
	// Validate all visuals before creating a draft. The installer has no access to application storage.
	for (const { source, spec } of elements) await analytics("/runs/visual", { source, spec });
	const { id } = await analytics("/dashboards", canvas);
	for (const element of elements) await analytics("/dashboards/" + id + "/elements", element);
	await analytics("/canvases/" + id + "/publish", {});
	console.log(canvas.title, base + "/analytics/view/dashboard?canvas=" + id);
}
