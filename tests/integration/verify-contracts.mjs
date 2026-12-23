// Exercise real application reads against the isolated factory workspace.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { chromium } from "playwright-core";

const port = process.env.WORKSPACE_PORT;
assert(process.env.WORKSPACE_BUILD === "workspace-test" && port && port !== "5391");
const baseURL = "http://127.0.0.1:" + port;
const catalog = "/products/analytics/api/analytics/catalog/schemas";
const sources = "/products/explorer/api/analytics/explorer/sources";
const plan = "production_plan@1";
const failures = "failures_by_site@1";
async function get(path) {
	const response = await fetch(baseURL + path, { signal: AbortSignal.timeout(10000) });
	assert(response.ok, path + " " + response.status);
	return response.json();
}
async function planRun() {
	const tables = (await get(catalog)).find((s) => s.schema_name === "ontology").tables;
	assert.deepEqual(tables.map((t) => t.table_name).sort(), [failures, plan]);
	return tables.find((t) => t.table_name === plan).run_id;
}
const run = await planRun();
assert.deepEqual((await get(sources)).sources.map((s) => s.pipeline), [failures]);

if (process.argv.includes("--offline")) {
	const result = await fetch(baseURL + sources + "/preview", {
		method: "POST", headers: { "Content-Type": "application/json" },
		body: JSON.stringify((await get(sources)).sources[0]),
	});
	assert(result.ok && (await result.json()).rows.length > 0);
	console.log("Both catalogs and an Explorer preview work with Registrar stopped.");
	process.exit(0);
}

const browser = await chromium.launch(process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" });
const explorer = await browser.newPage({ baseURL });
const editor = await browser.newPage({ baseURL });
const errors = [];
for (const page of [editor, explorer]) {
	page.setDefaultTimeout(30000);
	page.on("pageerror", (error) => errors.push(error.message));
}
const button = (page, name) => page.getByRole("button", { name, exact: true });
const click = (name) => button(explorer, name).click();
async function checkSavedChart() {
	const path = "/products/registrar/api/registrar/applications/" + process.env.WORKSPACE_ANALYTICS_APPLICATION_ID + "/contract";
	const { revision, resources } = await get(path);
	const dashboard = JSON.parse(await readFile(new URL("../../examples/dashboards/production.json", import.meta.url), "utf8"));
	const { source, spec } = dashboard.elements[0];
	const render = () => editor.request.post("/products/analytics/api/analytics/runs/visual", {
		data: { source, spec, publication_runs: { [plan]: run } },
	});
	const withdrawn = resources.filter((r) => r.name !== plan);
	const changed = await editor.request.put(path, { data: { revision, resources: withdrawn } });
	assert(changed.ok());
	try {
		assert.equal((await render()).status(), 404);
	} finally {
		const restored = await editor.request.put(path, { data: { revision: revision + 1, resources } });
		assert(restored.ok());
	}
	const chart = await render();
	assert(chart.ok());
	assert.equal((await chart.json()).publication_runs[plan], run);
}

async function change(choice, revision) {
	await button(editor, choice + " " + plan).click();
	await button(editor, "Review changes").click();
	await button(editor, "Save Contract").click();
	await editor.getByText(new RegExp("Revision " + revision + " ·")).waitFor();
	assert.equal(await planRun(), run);
}
try {
	await editor.goto("/registrar");
	await button(editor, "Explorer").click();
	await button(editor, "Open Contract").click();
	await explorer.goto("/explorer");
	await click("Sources");
	await button(explorer, "Preview " + failures).waitFor();
	assert.equal(await button(explorer, "Preview " + plan).count(), 0);
	await click("Preview " + failures);
	await explorer.getByRole("table", { name: "Source preview" }).waitFor();
	const initial = await get("/products/registrar/api/registrar/applications/" + process.env.WORKSPACE_EXPLORER_APPLICATION_ID + "/contract");
	await change("Provide", initial.revision + 1);
	await click("Refresh");
	await click("Preview " + plan);
	await explorer.getByRole("heading", { name: plan + " · Run " + run, exact: true }).waitFor();
	await explorer.getByText("Showing the first 10 rows").waitFor();
	const saved = (await get(sources)).selected;
	assert.deepEqual(saved, { pipeline: plan, run_id: run });
	await change("Exclude", initial.revision + 2);
	await click("Refresh");
	await explorer.getByText(/Source unavailable/).waitFor();
	assert.equal(await button(explorer, "Preview " + plan).count(), 0);
	assert.equal(await explorer.getByRole("table", { name: "Source preview" }).count(), 0);
	const retry = await explorer.request.post(sources + "/preview", { data: saved });
	assert.equal(retry.status(), 404);
	assert.deepEqual((await get(sources)).selected, saved);
	await click("Preview " + failures);
	await explorer.getByRole("table", { name: "Source preview" }).waitFor();
	assert.equal((await get(sources)).selected.pipeline, failures);
	await click("Clear");
	await button(explorer, "Clear").waitFor({ state: "hidden" });
	assert.equal((await get(sources)).selected, null);
	await checkSavedChart();
	assert.deepEqual(errors, []);
	console.log("Explorer follows Contract changes, rejects a withdrawn run and allows reselection. Analytics retains both datasets.");
} catch (error) {
	for (const page of [editor, explorer]) console.error(page.url(), (await page.locator("body").innerText()).slice(-850));
	throw error;
} finally {
	await browser.close();
}
