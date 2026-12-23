import assert from "node:assert/strict";
import { chromium } from "playwright-core";

// Check the connected factory through the deployed shell. The browser simulates waiting and failure without changing a publication.
const baseURL = "http://127.0.0.1:" + (process.env.WORKSPACE_PORT ?? 5391);
const browser = await chromium.launch(
	process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" },
);
const page = await browser.newPage({ baseURL, locale: "en-US", viewport: { width: 1400, height: 860 } });
const errors = [];
const reads = new Set();
const dialog = page.getByRole("dialog");
const click = (name) => page.getByRole("button", { name, exact: true }).click();
const open = (id) => page.goto("/ontology/pipelines?pipeline=" + encodeURIComponent(id));
const report = "failures_by_site@1";
const pair = "lot_gauges@1";
const gauge = "gauges@1";
let simulate = false;
let analytics = false;

page.on("pageerror", (error) => errors.push(error.message));
page.on("response", (response) => {
	if (response.status() >= 400) errors.push(response.status() + " " + response.url());
});
await page.route("**/*", async (route) => {
	const request = route.request();
	const { pathname } = new URL(request.url());
	if (
		analytics &&
		request.method() === "POST" &&
		/^\/products\/analytics\/api\/analytics\/canvases\/\d+\/thumbnail$/.test(pathname)
	) {
		console.log("Blocked the Analytics viewer's optional thumbnail write during verification.");
		return route.abort();
	}
	if (
		request.method() !== "GET" &&
		!(analytics && request.method() === "POST" && pathname === "/products/analytics/api/analytics/runs/visual")
	) {
		errors.push(request.method() + " " + pathname);
		return route.abort();
	}
	if (pathname.includes("/api/")) reads.add(pathname);
	if (simulate && pathname.endsWith("/ontology/refresh-policies")) {
		const response = await route.fetch();
		const policies = await response.json();
		for (const policy of policies) {
			if (policy.pipeline === pair) {
				Object.assign(policy.decision, {
					state: "waiting",
					waiting_for: [gauge],
					changed_tables: ["raw.factory_results"],
				});
			}
			if (policy.pipeline === gauge) {
				Object.assign(policy.decision, {
					state: "blocked",
					blockers: [{ reason: "stopped_refresh", dependency: "999999" }],
				});
			}
		}
		return route.fulfill({ response, json: policies });
	}
	if (simulate && pathname.endsWith("/ontology/runs/999999")) {
		const now = new Date().toISOString();
		return route.fulfill({
			json: {
				id: 999999,
				status: "failed",
				attempt: 1,
				binding_id: 7,
				kind: "refresh",
				runtime: "local",
				engine: "duckdb",
				created_at: now,
				finished_at: now,
				inputs: {},
				error: "Duplicate gauge key",
			},
		});
	}
	return route.continue();
});

try {
	await open(report);
	await click("Inspect output Failures by site");
	await page.getByText("Toledo", { exact: true }).first().waitFor();
	await click("Run history");
	const summary = dialog.getByRole("region", { name: "Refresh status" });
	await summary.getByText("Current", { exact: true }).waitFor();
	const pin = Number((await summary.getByRole("button", { name: /^run #/ }).innerText()).split("#")[1]);
	assert(pin > 0);
	await dialog.getByText("Refresh decisions", { exact: true }).click();
	await dialog.getByRole("list").first().waitFor();
	await click("Close");
	await click("Inspect source Quality exports · Inspection results");
	await dialog.getByText("Last success", { exact: true }).waitFor();
	await dialog.getByText("Used by this publication", { exact: true }).first().waitFor();
	await click("Close");
	assert(reads.has("/products/ontology/api/ontology/refresh-decisions"));

	simulate = true;
	await open(pair);
	await click("Run history");
	await summary.getByText(/Waiting for/).waitFor();
	await summary.getByRole("button", { name: "Gauge", exact: true }).click();
	await page.waitForURL((url) => url.searchParams.get("pipeline") === gauge);
	await click("Run history");
	await summary.getByText("Blocked", { exact: true }).waitFor();
	await click("Run #999999");
	await dialog.getByText("Duplicate gauge key", { exact: true }).waitFor();
	assert(await summary.getByRole("button", { name: /^run #/ }).isVisible());
	await click("Close");

	simulate = false;
	assert.deepEqual(errors, []);
	analytics = true;
	reads.clear();
	await page.goto("/analytics/dashboards");
	const visuals = [];
	page.on("response", (response) => {
		if (response.url().endsWith("/runs/visual")) visuals.push(response);
	});
	await page.getByRole("link", { name: "Inspection failures", exact: true }).click();
	await page.getByText("Cleveland", { exact: true }).first().waitFor();
	await page.waitForLoadState("networkidle");
	assert.equal(visuals.length, 5);
	for (const response of visuals) {
		assert.equal(response.request().postDataJSON().publication_runs[report], pin);
		assert.equal((await response.json()).publication_runs[report], pin);
	}
	assert(!Array.from(reads).some((key) => key.startsWith("/products/ontology/")));
	assert.deepEqual(errors, []);
	console.log(
		"Read-only lineage, decisions, source delivery, simulated wait and failure passed. Five visuals used run",
		pin,
	);
} catch (error) {
	console.error(page.url(), errors, (await page.locator("body").innerText()).slice(0, 700));
	throw error;
} finally {
	await browser.close();
}
