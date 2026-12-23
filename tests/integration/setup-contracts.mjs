// Test fixture only. The shared workspace is configured through Registrar.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const port = process.env.WORKSPACE_PORT;
assert(process.env.WORKSPACE_BUILD === "workspace-test" && port && port !== "5391");
const base = "http://127.0.0.1:" + port + "/products/registrar/api/registrar";
async function request(method, path, data) {
	const response = await fetch(base + path, {
		method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data), signal: AbortSignal.timeout(15000),
	});
	assert(response.ok, path + " " + response.status);
	return response.json();
}

assert.deepEqual(await request("GET", "/applications"), []);
const { products } = JSON.parse(await readFile(new URL("./application.json", import.meta.url), "utf8"));
const resources = await request("GET", "/resources");

// Verify the editor and the data service preserve readiness metadata across HTTP.
const requirements = JSON.parse(await readFile(new URL("../../examples/inputs/inspection-tools.json", import.meta.url), "utf8"));
requirements.capabilities[0].inputs[0].max_source_age_seconds = 3600;
const evaluated = await request("POST", "/contracts/evaluate", { revision: 0, resources: [], requirements, bindings: [] });
assert.equal(evaluated.requirements.capabilities[0].inputs[0].max_source_age_seconds, 3600);
assert.equal(evaluated.capabilities[0].ready, false);

for (const name of ["Analytics", "Explorer"]) {
	const product = name.toLowerCase();
	const { version } = products.find((item) => item.id === product);
	const app = await request("POST", "/applications", {
		name, origin: "installed", owner: "Quality", purpose: "Factory reporting", product, version,
	});
	assert.match(app.id, /^[a-f0-9-]{36}$/);
	const choices = ["failures_by_site@1", "production_plan@1"].map((pipeline) => {
		const { kind, name, definition } = resources.find((item) => item.kind === "dataset" && item.name === pipeline);
		const provided = product === "analytics" || name === "failures_by_site@1";
		return { kind, name, provided, definition: provided ? definition : null };
	});
	await request("PUT", "/applications/" + app.id + "/contract", { revision: 0, resources: choices });
	console.log("WORKSPACE_" + product.toUpperCase() + "_APPLICATION_ID=" + app.id);
}
