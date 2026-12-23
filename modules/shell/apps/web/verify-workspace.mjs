// Read only. A new installation contributes its own routes and entry point.
import assert from "node:assert/strict";

const base = process.env.WORKSPACE_URL || "http://127.0.0.1:" + (process.env.WORKSPACE_PORT || 5391);

async function get(path) {
	const url = new URL(path, base);
	assert.equal(url.origin, new URL(base).origin);
	const response = await fetch(url, { signal: AbortSignal.timeout(15000), redirect: "error" });
	assert(response.ok, path + " returned " + response.status);
	return response;
}

await get("/readyz");
const root = await get("/");
const match = (await root.text()).match(/<script type="application\/json" id="workspace">(.+?)<\/script>/s);
assert(match, "Missing workspace document");
const { products, revision, routes } = JSON.parse(match[1]);
assert.equal(root.headers.get("x-shell-revision"), revision);
assert(products.length, "Install a hosted application first");
for (const product of products) {
	const entry = await get(product.entry);
	assert.match(entry.headers.get("content-type") ?? "", /javascript/);
	await entry.body.cancel();
	for (const { route } of product.navigation) {
		assert.equal(routes[route]?.product, product.id, route);
		const page = await get(route);
		assert.equal(page.headers.get("x-shell-revision"), revision, route);
		await page.body.cancel();
	}
	console.log(product.id, product.version, product.navigation.map(({ route }) => route).join(", "));
}
