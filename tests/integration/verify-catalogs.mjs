// Exercise the installed examples without changing a registration, Contract or saved selection.
import assert from "node:assert/strict";

const base = process.env.WORKSPACE_URL || "http://127.0.0.1:" + (process.env.WORKSPACE_PORT || 5391);
async function read(product, path) {
	const url = new URL("/products/" + product + "/api/" + path, base);
	const res = await fetch(url, { signal: AbortSignal.timeout(30000), redirect: "error" });
	assert(res.ok, url.pathname + " returned " + res.status);
	return res.json();
}

const apps = await read("registrar", "registrar/applications");
const byPipeline = (a, b) => a.pipeline.localeCompare(b.pipeline);

async function check(product, sources) {
	const app = apps.find((row) => row.product === product);
	assert(app, "Link the " + product + " installation in Registrar");
	const contract = await read("registrar", "registrar/applications/" + app.id + "/contract");
	assert(contract, "Save a Contract for " + product);
	const publications = await read("ontology", "applications/" + app.id + "/ontology/publications");
	const provided = new Set(contract.resources.filter((r) => r.kind === "dataset" && r.provided).map((r) => r.name));
	for (const { pipeline } of publications) {
		assert(provided.has(pipeline), product + " received an unselected dataset " + pipeline);
	}
	const expected = publications.map(({ pipeline, run_id }) => ({ pipeline, run_id }));
	assert.deepEqual(sources.sort(byPipeline), expected.sort(byPipeline), product + " differs from its scoped catalog");
	assert(expected.length, "Provide at least one dataset to exercise " + product);
	console.log(product, "Contract revision", contract.revision, sources.length, "matching publications");
}

const catalog = await read("analytics", "analytics/catalog/schemas");
const schema = catalog.find((item) => item.schema_name === "ontology");
assert(!schema?.connection_error, schema?.connection_error);
await check("analytics", (schema?.tables ?? []).map(({ table_name, run_id }) => ({ pipeline: table_name, run_id })));
const explorer = await read("explorer", "analytics/explorer/sources");
assert(explorer.configured, "Explorer connection missing");
await check("explorer", explorer.sources);
