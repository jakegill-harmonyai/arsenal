import assert from "node:assert/strict";
import { chromium } from "playwright-core";

// Run only against the disposable, keyless Compose project started by make test-products.
const baseURL = "http://127.0.0.1:" + (process.env.TEST_PORT ?? 5392);
const browser = await chromium.launch(
	process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" },
);
const page = await browser.newPage({ baseURL, locale: "en-US", viewport: { width: 1400, height: 860 } });
// Allow a cold Iceberg query to finish before timing out the hosted workflow.
page.setDefaultTimeout(35000);
const requests = [];
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("request", (request) => requests.push(new URL(request.url()).pathname));
page.on("response", (response) => {
	if (
		response.status() === 404 &&
		new URL(response.url()).pathname.startsWith("/products/ontology/api/ontology/drafts/")
	)
		return;
	if (response.status() >= 400) errors.push(response.status() + " " + response.url());
});
page.on("console", (msg) => {
	if (msg.type() === "error") console.log(msg.text().slice(0, 240));
});
const click = (name) => page.getByRole("button", { name, exact: true }).click();
const link = (name) => page.getByRole("link", { name, exact: true }).click();
const heading = (name) => page.getByRole("heading", { name, exact: true }).waitFor();
const unique = "Workspace " + Date.now();
const primary = (locator) => locator.evaluate((el) => getComputedStyle(el).getPropertyValue("--primary").trim());
const workspaceNav = page.getByRole("navigation", { name: "Workspace" });

async function addAxis(name) {
	const from = await page.getByRole("button", { name }).boundingBox();
	const to = await page.getByText("Drag from Columns", { exact: true }).first().boundingBox();
	assert(from && to);
	await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
	await page.mouse.down();
	await page.mouse.move(from.x + 30, from.y - 20, { steps: 6 });
	await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 20 });
	await page.mouse.up();
}

try {
	await page.goto("/");
	await heading("Dashboards");
	await page.getByText("New dashboard", { exact: true }).waitFor();
	assert(!requests.some((path) => path.startsWith("/products/explorer/") || path.endsWith(".json")));
	assert(!requests.some((path) => path.includes("BuilderPage-")));
	const documents = await page.evaluate(() => performance.timeOrigin);
	const shellPrimary = await primary(workspaceNav);
	const productPrimary = await primary(page.locator('[data-product="analytics"]'));
	assert(productPrimary && shellPrimary);
	assert.notEqual(productPrimary, shellPrimary);
	assert.equal(await primary(page.locator("html")), productPrimary);
	for (const kind of ["dashboard", "report"]) {
		const label = kind === "dashboard" ? "Dashboards" : "Reports";
		if (kind === "report") await link("Reports");
		const title = unique + " " + kind;
		await page.getByText("New " + kind, { exact: true }).click();
		const input = page.getByRole("textbox", { name: new RegExp(kind + " name", "i") });
		const prompt = page.getByPlaceholder("Ask the agent…");
		await prompt.fill("Draft question");
		await input.fill(title);
		const dialog = page.waitForEvent("dialog");
		await page.evaluate(() => history.back());
		await (await dialog).dismiss();
		await page.waitForURL("**/analytics/" + kind);
		await page.waitForURL(new RegExp("/analytics/" + kind + "[?]canvas=[0-9]+$"));
		const saved = page.url();
		assert.equal(await prompt.inputValue(), "Draft question");
		assert.equal(await input.inputValue(), title);
		if (kind === "report") {
			await click("Charts");
			await click("Bar");
			await page.getByRole("button", { name: /Failures by site/ }).waitFor();
			await page.getByRole("button", { name: /Production plan/ }).click();
			await page.getByRole("button", { name: /Planned units/ }).waitFor();
			await addAxis(/Part/);
			await page.getByText("Drag from Columns", { exact: true }).waitFor();
			// An incomplete spec can return an empty dataset while the axes are being edited.
			const [chart] = await Promise.all([
				page.waitForResponse((response) => {
					if (!response.url().endsWith("/runs/visual")) return false;
					const body = response.request().postDataJSON();
					return body.source.table_name === "production_plan@1" && body.spec.encoding.y?.field === "planned_units";
				}),
				addAxis(/Planned units/),
			]);
			assert(chart.ok(), "Production chart returned " + chart.status());
			const { datasets } = await chart.json();
			assert(datasets.main.values.some((row) => row.part === "Gearbox" && Object.values(row).includes(6660)));
			await page.getByText("Gearbox", { exact: true }).first().waitFor();
		}
		const published = page.waitForResponse((response) => response.url().endsWith("/publish"));
		await click("Publish");
		assert((await published).ok());
		await page.goBack();
		await heading(label);
		await link(title);
		await page.waitForURL(saved.replace("/analytics/", "/analytics/view/"));
		if (kind === "report") await page.getByText("Gearbox", { exact: true }).first().waitFor();
		await page.waitForLoadState("networkidle");
		if (kind === "report") {
			// Exercise the real print portal without launching an OS dialog.
			await page.evaluate(() => {
				window.print = () => document.documentElement.setAttribute("data-print-ready", "");
			});
			await click("Print");
			await page.locator("html[data-print-ready]").waitFor({ state: "attached" });
			const printout = page.locator("body > [data-report-printout]");
			assert.equal(await primary(printout), productPrimary);
			await page.emulateMedia({ media: "print" });
			await printout.waitFor({ state: "visible" });
			await page.emulateMedia({ media: "screen" });
			await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));
			await printout.waitFor({ state: "detached" });
		}
		await page.goBack();
		await heading(label);
		await page.getByLabel("Edit " + title).click();
		await page.waitForFunction(
			(value) => Array.from(document.querySelectorAll("input")).some((el) => el.value === value),
			title,
		);
		assert.equal(page.url(), saved);
		if (kind === "dashboard") {
			const turn = page.waitForResponse("**/products/analytics/api/agent/turns");
			await prompt.fill("Test without provider credentials");
			await click("Send");
			const response = await turn;
			assert.match(response.headers()["content-type"], /event-stream/);
			assert.match(await response.text(), /not set up/);
		}
		await page.goBack();
		await heading(label);
		console.log(label, "draft guard, first save, preserved assistant, publish, viewer and reopen passed.");
	}
	await link("AI Search");
	await page.getByPlaceholder("Ask questions about your data…").waitFor();
	assert.equal(await page.title(), "AI Search · Workspace");
	assert.equal(documents, await page.evaluate(() => performance.timeOrigin));
	await click("Add to message");
	const chooser = page.waitForEvent("filechooser");
	const upload = page.getByRole("menuitem", { name: /Upload files/ });
	assert.equal(await primary(upload), await primary(page.locator('[data-product="explorer"]')));
	await upload.click();
	const uploaded = page.waitForResponse((r) => r.url().endsWith("/files") && r.request().method() === "POST");
	await (
		await chooser
	).setFiles({ name: "readings.csv", mimeType: "text/csv", buffer: Buffer.from("station,reading\nTestStation,17\n") });
	assert((await uploaded).ok());
	await page.waitForURL(/explorer[?]session=\d+/);
	const session = page.url();
	await page.locator('button[title="readings.csv"]').click();
	await page.getByText("TestStation", { exact: true }).first().waitFor();
	await page.keyboard.press("Escape");
	await page.getByPlaceholder("Ask questions about your data…").fill("Test without provider credentials");
	const stream = page.waitForResponse((r) => r.url().endsWith("/turns"));
	await click("Send");
	const answer = await stream;
	assert.match(answer.headers()["content-type"], /event-stream/);
	assert.match(await answer.text(), /not set up/);
	await link("Dashboards");
	await heading("Dashboards");
	assert.equal(await page.locator("[data-product]").count(), 1);
	await page.goBack();
	await page.waitForURL(session);
	await page.getByPlaceholder("Ask questions about your data…").waitFor();
	assert(!requests.some((path) => path.startsWith("/api/")));
	requests.length = 0;
	await page.reload();
	await page.getByPlaceholder("Ask questions about your data…").waitFor();
	await page.waitForLoadState("networkidle");
	assert(requests.some((path) => /\/products\/explorer\/api\/analytics\/explorer\/sessions\/\d+$/.test(path)));
	assert(!requests.some((path) => path.startsWith("/products/analytics/")));
	assert.deepEqual(errors, []);
	console.log("AI Search session, CSV preview, cross-product history and independent deep link passed.");

	assert(!requests.some((path) => path.startsWith("/products/ontology/")));
	const beforeOntology = await page.evaluate(() => performance.timeOrigin);
	await link("Ontology");
	await heading("Discover");
	assert.equal(await primary(workspaceNav), shellPrimary);
	assert.equal(await primary(page.locator("html")), await primary(page.locator('[data-product="ontology"]')));
	assert.deepEqual(
		await page
			.locator('link[rel="stylesheet"][href^="/products/"]')
			.evaluateAll((links) => [...new Set(links.map((link) => new URL(link.href).pathname.split("/")[2]))]),
		["ontology"],
	);
	console.log("Document themes, menu and print portals, style cleanup and workspace isolation passed.");
	const resources = page.getByRole("navigation", { name: "Ontology resources" });
	assert.equal(await resources.getByText(/Datasets|Measures/).count(), 0);
	assert.equal(await page.getByRole("button", { name: "Open Failures by site" }).count(), 0);
	await resources.getByRole("button", { name: "Properties 9" }).click();
	await heading("Properties");
	const properties = page.getByRole("table");
	assert.equal(await properties.getByRole("row").count(), 10);
	assert.equal(await properties.getByRole("columnheader", { name: "Measure" }).count(), 0);
	assert.equal(await properties.getByText("failed_checks").count(), 0);
	await properties.getByRole("row", { name: /completed_at/ }).getByRole("button", { name: "Inspection" }).click();
	await heading("Inspection");
	await page.getByLabel("Definition", { exact: true }).click();
	await page.getByRole("group", { name: "Object types" }).waitFor();
	assert.equal(await page.getByRole("group", { name: "Datasets" }).count(), 0);
	await page.keyboard.press("Escape");
	await page.getByRole("tab", { name: "Relationships" }).click();
	await click("Production Lot");
	await heading("Production Lot");
	await click("View lineage");
	await click("View definition");
	await heading("Production Lot");
	await link("Pipelines");
	await page.getByLabel("Pipeline", { exact: true }).click();
	await page.getByRole("group", { name: "Datasets" }).getByRole("option", { name: "Failures by site" }).click();
	const graph = page.getByRole("region", { name: "Mapping graph" });
	await graph.waitFor();
	const table = page.getByRole("table");
	const graphHeight = () => graph.evaluate((element) => element.clientHeight);
	const fullHeight = await graphHeight();
	assert.equal(await table.count(), 0);
	await click("Inspect output Failures by site");
	await table.getByRole("cell", { name: "Toledo" }).waitFor();
	const summary = page.getByText("3 rows – 4 columns", { exact: true });
	await summary.waitFor();
	assert.equal(await table.getByRole("cell").count(), 12);
	const padding = table.locator(':scope > [aria-hidden="true"]');
	await padding.waitFor();
	assert(await padding.evaluate((area) => {
		const cells = area.firstElementChild.firstElementChild.children;
		const headers = area.parentElement.querySelectorAll('[role="columnheader"]');
		const bottom = area.firstElementChild.lastElementChild.getBoundingClientRect().bottom;
		return bottom >= area.getBoundingClientRect().bottom - 1 && cells.length === headers.length &&
			[...cells].every((cell, i) => cell.offsetWidth === headers[i].offsetWidth);
	}));
	assert((await graphHeight()) < fullHeight);
	assert.equal(await page.getByRole("tablist").count(), 0);
	await graph.locator(".react-flow__pane").click({ position: { x: 5, y: 5 } });
	await table.waitFor({ state: "detached" });
	assert.equal(await summary.count(), 0);
	assert.equal(await graphHeight(), fullHeight);
	assert.equal(await page.title(), "Pipelines · Workspace");
	assert.equal(beforeOntology, await page.evaluate(() => performance.timeOrigin));
	assert(requests.includes("/products/ontology/api/ontology/object-types"));
	assert(!requests.some((path) => path.includes("/ontology/customers")));
	assert.equal(await page.getByRole("combobox", { name: /customer/i }).count(), 0);
	const connections = page.locator(".react-flow__edge-path");
	await connections.nth(6).waitFor({ state: "attached" });
	assert.equal(await connections.count(), 7);
	assert.equal(await page.locator(".react-flow__node").count(), 8);
	await click("Inspect raw.erp_cells");
	await page.getByRole("table", { name: /raw\.erp_cells/ }).getByRole("columnheader").first().waitFor();
	await click("Inspect transformation inspections");
	await page.getByRole("table", { name: /Mapped inspections/ }).waitFor();
	await click("Inspect row 1");
	await page.getByRole("dialog").getByText(/Lookup 1/).waitFor();
	await page.keyboard.press("Escape");
	const selectionURL = page.url();
	assert.equal(await page.getByRole("button", { name: "View definition" }).count(), 0);
	await click("View schema");
	const schema = page.getByRole("dialog", { name: "Failures by site schema" });
	await schema.getByRole("columnheader", { name: "Column", exact: true }).waitFor();
	await schema.getByRole("columnheader", { name: "Measure" }).waitFor();
	await schema.getByText("Individual failed checks").waitFor();
	await schema.getByRole("button", { name: "Close" }).click();
	await schema.waitFor({ state: "detached" });
	assert.equal(await page.title(), "Pipelines · Workspace");
	await page.getByRole("table", { name: /Mapped inspections/ }).waitFor();
	assert.equal(page.url(), selectionURL);
	await click("Datasets");
	const datasets = page.getByRole("table", { name: "Published datasets" });
	await datasets.waitFor();
	assert.equal(await datasets.getByRole("row").count(), 3);
	assert.equal(await graph.count(), 0);
	const searchDatasets = page.getByRole("searchbox", { name: "Search datasets" });
	await searchDatasets.fill("planned_units");
	await click("Production plan");
	const plan = page.getByRole("table", { name: "Production plan" });
	await plan.getByText("Gearbox", { exact: true }).first().waitFor();
	await page.getByText("240 rows – 6 columns", { exact: true }).waitFor();
	await click("View schema");
	await page.getByRole("dialog").getByText("Units scheduled for production on the order").waitFor();
	await page.keyboard.press("Escape");
	await click("Datasets");
	assert.equal(await searchDatasets.inputValue(), "planned_units");
	await click("Back to lineage");
	await page.getByRole("table", { name: /Mapped inspections/ }).waitFor();
	assert.equal(page.url(), selectionURL);
	await link("Dashboards");
	await heading("Dashboards");
	assert.equal(await page.locator('[data-product="ontology"]').count(), 0);
	await page.goBack();
	await page.getByRole("table", { name: /Mapped inspections/ }).waitFor();
	requests.length = 0;
	await page.reload();
	await page.getByRole("table", { name: /Mapped inspections/ }).waitFor();
	assert(!requests.some((path) => /^\/products\/(analytics|explorer)\//.test(path) || path.startsWith("/api/")));
	assert.deepEqual(errors, []);
	console.log("Ontology resources, pipeline previews, history and independent deep links passed.");

	await link("Dashboards");
	await heading("Dashboards");
	requests.length = 0;
	for (const [title, dataset, label, total] of [
		["Inspection failures", "failures_by_site@1", "Dayton", 121],
		["Production plan", "production_plan@1", "Gearbox", 26280],
	]) {
		const visuals = [];
		// Each example has three KPIs, a breakdown and a detail table. SPA navigation
		// can inherit the previous page's network idle state before these finish.
		await Promise.all([
			page.waitForResponse((response) => {
				if (!response.url().endsWith("/runs/visual")) return false;
				visuals.push(response);
				return visuals.length === 5;
			}),
			link(title),
		]);
		await page.waitForURL(/analytics\/view\/dashboard\?canvas=/);
		await page.getByText(label, { exact: true }).first().waitFor();
		let run;
		const values = [];
		for (const response of visuals) {
			const body = response.request().postDataJSON();
			assert.equal(body.source.table_name, dataset);
			const result = await response.json();
			run ??= result.publication_runs[dataset];
			assert(run > 0);
			assert.equal(body.publication_runs[dataset], run);
			assert.equal(result.publication_runs[dataset], run);
			values.push(...result.datasets.main.values);
		}
		assert(values.some((row) => Object.values(row).includes(total)));
		await page.goBack();
		await heading("Dashboards");
	}
	assert(!requests.some((path) => path.startsWith("/products/ontology/")));
	assert.deepEqual(errors, []);
	console.log("Both saved dashboards use the generic Analytics visual route and consistent publication runs.");
} catch (error) {
	console.log(page.url(), (await page.locator("body").innerText()).slice(0, 520), errors);
	console.log(requests.slice(-10));
	throw error;
} finally {
	await browser.close();
}
