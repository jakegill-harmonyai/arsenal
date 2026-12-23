// Run only against a disposable workspace with the factory publications.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch(
	process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" },
);
const page = await browser.newPage({
	baseURL: "http://127.0.0.1:" + (process.env.TEST_PORT ?? 5392),
	viewport: { width: 1320, height: 860 },
});
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("response", (r) => {
	if (r.status() >= 400) errors.push([r.status(), r.url()]);
});
page.setDefaultTimeout(9000);
const button = (name) => page.getByRole("button", { name, exact: true });
const click = (name) => button(name).click();
const fill = (label, value) => page.getByLabel(label, { exact: true }).fill(value);
const title = (name) => page.getByRole("heading", { name, exact: true }).waitFor();
const tab = (name) => page.getByRole("tab", { name, exact: true }).click();
const appName = "Gauge Calibration";
const api = "/products/registrar/api/registrar";
const screenshot = async (name) => {
	if (process.env.REGISTRAR_SCREENSHOTS)
		await page.screenshot({ path: process.env.REGISTRAR_SCREENSHOTS + "/" + name + ".png" });
};
async function register(name) {
	await fill("Application name", name);
	await fill("Owner", "Quality");
	await fill("Purpose", "Track gauge calibration across production lots");
	await click("Register");
	await title(name);
}
try {
	await page.goto("/registrar");
	await title("Applications");
	await click("Register application");
	await register(appName);
	const id = new URL(page.url()).searchParams.get("application");
	assert(id);
	await click("Open Contract");
	await click("Provide InspectedWith");
	assert(await button("Review changes").isDisabled());
	await page.getByRole("alert").getByRole("button", { name: "Provide Gauge", exact: true }).click();
	await page.getByRole("alert").getByRole("button", { name: "Provide ProductionLot", exact: true }).click();
	await click("Exclude production_plan@1");
	await click("Preview InspectedWith");
	await click("Reverse direction");
	await fill("Gauge reference", "G-MCH-C01-1");
	await click("Follow link");
	await page.getByText("60 rows for G-MCH-C01-1", { exact: true }).waitFor({ timeout: 20000 });
	await page.getByText("LOT-8000", { exact: true }).waitFor();
	await screenshot("preview");
	await page.keyboard.press("Escape");
	await click("Review changes");
	await click("Save Contract");
	await page.getByText(/Revision 1.*3 provided.*1 excluded/).waitFor();
	await page.reload();
	await page.getByText(/Revision 1.*3 provided.*1 excluded/).waitFor();
	await screenshot("contract");
	await tab("Overview");
	await click("Edit registration");
	await fill("Installation name", "calibration");
	await fill("Release version", "1.0.0");
	await click("Save changes");
	await click("Fork");
	await register("Mill Calibration");
	assert.notEqual(new URL(page.url()).searchParams.get("application"), id);
	await click("Open Contract");
	await page.getByText(/No saved Contract/).waitFor();
	await click("Applications");
	await click("Analytics");
	await page.getByText("ONTOLOGY_APPLICATION_ID=" + process.env.WORKSPACE_ANALYTICS_APPLICATION_ID).waitFor();
	await button("Copy setting").waitFor();
	await click("Open Contract");
	await page.getByText(/Revision 1.*2 provided/).waitFor();
	await click("Preview failures_by_site@1");
	await page.getByText("site", { exact: true }).waitFor();
	await page.keyboard.press("Escape");
	await click("Applications");
	await button("3 provided").waitFor();
	await screenshot("applications");
	await fill("Search applications", "InspectedWith");
	await button(appName).waitFor();
	assert.equal(await button("Mill Calibration").count(), 0);
	const original = await (await page.request.get(api + "/applications/" + id + "/contract")).json();
	assert.equal(original.revision, 1);
	assert.equal(original.resources.length, 4);
	const stale = await page.request.put(api + "/applications/" + id + "/contract", {
		data: { revision: 0, resources: [] },
	});
	assert.equal(stale.status(), 409);
	await page.getByRole("link", { name: "Ontology", exact: true }).click();
	await page.waitForURL("**/ontology");
	await page.getByRole("link", { name: "Registrar", exact: true }).click();
	await title("Applications");
	assert.deepEqual(errors, []);
	console.log(
		"Registrar verified through Shell with registrations, previews, isolated Contracts and conflict handling.",
	);
} catch (error) {
	console.error(page.url(), errors, (await page.locator("body").innerText()).slice(0, 1250));
	await screenshot("failed");
	throw error;
} finally {
	await browser.close();
}
