import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright-core";

const dir = await mkdtemp(resolve(tmpdir(), "shell-test-"));
const config = resolve(dir, "application.json");
const application = JSON.parse(await readFile("../../examples/application.json", "utf8"));
const release = JSON.parse(await readFile("../../.local/releases/inspections/1.0.0.json", "utf8"));
const modulePath = "/products/inspections/" + release.entry;
let server, lines, browser;

async function log(message) {
	for (;;) {
		const { value, done } = await lines.next();
		if (done) throw new Error("Shell stopped before " + message);
		const entry = JSON.parse(value);
		if (entry.msg === message) return entry;
		console.log(entry);
	}
}

async function open() {
	server = spawn(resolve("../api/.venv/bin/python"), ["-m", "src.main"], {
		cwd: resolve("../api"),
		env: {
			...process.env,
			SHELL_ADDR: "127.0.0.1:0",
			SHELL_CONFIG: config,
			SHELL_STATE: resolve(dir, "state.json"),
			SHELL_PRODUCTS: resolve("../../.local/products"),
		},
		stdio: ["ignore", "pipe", "inherit"],
	});
	lines = createInterface({ input: server.stdout })[Symbol.asyncIterator]();
	return "http://" + (await log("serving shell")).address;
}

async function stop() {
	if (!server || server.exitCode !== null || server.signalCode) return;
	const exited = once(server, "exit");
	server.kill("SIGTERM");
	await exited;
}

async function reload(next, valid) {
	await writeFile(config, JSON.stringify(next));
	server.kill("SIGHUP");
	await log(valid ? "activated workspace" : "workspace unchanged");
}

try {
	await cp("../../.local/releases", resolve(dir, "releases"), { recursive: true });
	await writeFile(config, JSON.stringify(application));
	const baseURL = await open();
	browser = await chromium.launch(
		process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" },
	);
	const page = await browser.newPage({ baseURL, viewport: { width: 1280, height: 800 } });
	page.setDefaultTimeout(6000);
	const errors = [];
	page.on("pageerror", (error) => {
		console.error(error);
		errors.push(error.message);
	});
	page.on("console", (msg) => {
		if (msg.type() === "error") console.log(msg.text());
	});
	const paths = [];
	const requests = [];
	page.on("request", (request) => requests.push(request));
	page.on("request", (request) => paths.push(new URL(request.url()).pathname));
	const heading = (name) => page.getByRole("heading", { name, exact: true }).waitFor();
	const button = (name) => page.getByRole("button", { name, exact: true }).click();
	const link = (name) => page.getByRole("link", { name, exact: true }).click();

	const gate = Promise.withResolvers();
	await page.route("**/shell/assets/main-*.js", async (route) => {
		await gate.promise;
		await route.continue();
	});
	const preloaded = page.waitForRequest((req) => req.url().includes("/inspections/assets/record-"));
	await page.goto("/inspections/record", { waitUntil: "commit" });
	await preloaded;
	assert(paths.includes(modulePath));
	gate.resolve();
	await heading("New inspection");
	assert(!paths.some((path) => path.startsWith("/products/assets/") || path.includes("/history-")));
	assert(!paths.some((path) => path.endsWith(".json") || path.includes("/api/")));
	assert(!requests.some((req) => ["xhr", "fetch"].includes(req.resourceType())));
	assert.equal(paths.filter((path) => path === modulePath).length, 1);
	const scripts = requests.filter((req) => req.url().includes("/shell/assets/") && req.url().endsWith(".js"));
	let size = 0;
	for (const request of scripts) {
		const headers = (await request.response()).headers();
		assert.equal(headers["content-encoding"], "gzip");
		assert.match(headers["cache-control"], /immutable/);
		size += Number(headers["content-length"]);
	}
	assert(size > 0 && size < 100 * 1024);
	console.log("Compressed host JavaScript", size, "bytes");
	await page.unrouteAll();
	console.log("Matched entry and lazy page start before the host runs.");

	await page.goto("/");
	await heading("Equipment");
	assert.equal(new URL(page.url()).pathname, "/assets");
	await page.getByRole("searchbox").fill("pump");
	assert.equal(await page.locator("tbody tr").count(), 2);
	await page.getByRole("searchbox").clear();
	await page.getByRole("searchbox").blur();
	assert.equal(await page.locator("aside").evaluate((el) => el.offsetHeight), 800);
	// A product can use ordinary document selectors and body portals. Its
	// resets and theme tokens must not change the shared navigation.
	const sidebar = page.getByRole("navigation", { name: "Workspace" });
	const snapshot = () =>
		sidebar.evaluate((el) => {
			const style = getComputedStyle(el);
			return [style.display, style.color, style.getPropertyValue("--primary")];
		});
	const before = await snapshot();
	const override = await page.addStyleTag({
		content: ":root { --primary: hotpink; } nav { display: none !important; }",
	});
	assert.equal(
		await page.locator("[data-product]").evaluate((el) => getComputedStyle(el).getPropertyValue("--primary").trim()),
		"hotpink",
	);
	assert.deepEqual(await snapshot(), before);
	await override.evaluate((el) => el.remove());
	console.log("Product theme and document selectors leave workspace controls unchanged.");
	if (process.env.SHELL_SCREENSHOT) await page.screenshot({ path: process.env.SHELL_SCREENSHOT });
	await link("Inspections");
	await heading("Inspection log");
	await button("New inspection");
	await heading("New inspection");
	await page.getByLabel("Asset ID").fill("P-101");
	await page.getByLabel("Observations").fill("Running");
	page.once("dialog", (dialog) => dialog.dismiss());
	await button("Close");
	await heading("New inspection");
	const discarded = page.waitForEvent("dialog");
	await page.evaluate(() => history.back());
	await (await discarded).dismiss();
	await page.waitForURL("**/inspections/record");
	await heading("New inspection");
	assert.equal(await page.getByLabel("Observations").inputValue(), "Running");
	await button("Save inspection");
	await page.waitForURL(/record\/[a-f0-9-]+$/);
	await heading("Edit inspection");
	await page.getByText("Inspection saved").waitFor();
	const saved = page.url();
	await page.goBack();
	await heading("Inspection log");
	await page.goto(saved);
	await heading("Edit inspection");
	assert.equal(await page.getByLabel("Observations").inputValue(), "Running");
	await button("Close");
	await heading("Inspection log");
	await link("Asset register");
	await heading("Equipment");
	assert.equal(await page.getByRole("searchbox").inputValue(), "");
	assert.equal(await page.locator("[data-product]").count(), 1);
	console.log("Dirty guard, first save, Back, deep link and disposal passed.");

	const slow = Promise.withResolvers();
	await page.route("**" + modulePath, async (route) => {
		await slow.promise;
		await route.continue();
	});
	await page.goto("/assets");
	const pending = page.waitForRequest("**" + modulePath);
	await link("Inspections");
	await pending;
	await link("Asset register");
	await heading("Equipment");
	const finished = page.waitForResponse("**" + modulePath);
	slow.resolve();
	await finished;
	await page.waitForLoadState("networkidle");
	await heading("Equipment");
	assert.equal(await page.locator("[data-product]").count(), 1);
	await page.unrouteAll();
	console.log("Simulating an unavailable entry module. The following load failures are expected.");
	await page.route("**" + modulePath, (route) => route.abort());
	await page.goto("/inspections");
	await page.getByRole("alert").waitFor();
	await link("Asset register");
	await heading("Equipment");
	await page.unrouteAll();
	console.log("A slow or unavailable product leaves the other product usable.");

	// A cached module must not mount without the matching theme.
	await page.route("**/products/inspections/" + release.styles[0], (route) => route.abort());
	await link("Inspections");
	await page.getByRole("alert").waitFor();
	assert.equal(await page.locator("[data-product]").count(), 0);
	await page.unrouteAll();
	await link("Asset register");
	await heading("Equipment");
	await link("Inspections");
	await heading("Inspection log");
	console.log("An unavailable product stylesheet blocks only its mount. Returning retries the stylesheet.");

	await page.goto("/inspections");
	await heading("Inspection log");
	const next = { ...application, revision: "local-2", products: application.products.slice(0, 1) };
	await reload(next, true);
	await button("New inspection");
	await heading("New inspection");
	console.log("An older tab can still open an unused lazy page after removal.");
	const fresh = await fetch(baseURL + "/inspections");
	assert.equal(fresh.status, 404);
	await page.goto("/");
	await heading("Equipment");
	assert.equal(await page.getByRole("link", { name: "Inspections" }).count(), 0);
	await reload({ ...next, home: "/missing" }, false);
	assert.equal((await fetch(baseURL + "/")).headers.get("X-Shell-Revision"), "local-2");
	await stop();
	const recovered = await open();
	assert.equal((await fetch(recovered + "/")).headers.get("X-Shell-Revision"), "local-2");
	await page.goto(recovered + "/assets");
	await heading("Equipment");
	await reload({ ...application, revision: "local-3" }, true);
	await page.reload();
	await heading("Equipment");
	await page.setViewportSize({ width: 390, height: 844 });
	await page.reload();
	await heading("Equipment");
	await button("Toggle sidebar");
	await link("Inspections");
	await heading("Inspection log");
	assert.equal(await page.locator("aside").count(), 0);
	assert.deepEqual(errors, []);
	console.log("Config-only removal, rejection and restart from last good revision passed.");
} finally {
	await browser?.close();
	await stop();
	await rm(dir, { recursive: true, force: true });
}
