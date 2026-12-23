import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parse } from "yaml";

const { components } = parse(readFileSync(new URL("../../deploy/application.yaml", import.meta.url), "utf8"));
const workspace = components.find(({ name }) => name === "workspace");
const { SHELL_WORKSPACE, SHELL_BASE_WORKSPACE } = workspace.values.env;
const base = JSON.parse(SHELL_BASE_WORKSPACE);
const { products } = JSON.parse(readFileSync(new URL("./application.json", import.meta.url)));
const expected = products.map(product => ({ ...product, service: product.id + "-web", port: 8080 }));
const isCore = ({ id }) => id === "ontology" || id === "registrar";

assert.deepEqual(base, expected.filter(isCore));
assert.deepEqual(JSON.parse(SHELL_WORKSPACE), []);
for (const pin of base) {
  const web = components.find(({ name }) => name === pin.service);
  assert(workspace.dependsOn.includes(web.name));
  assert.equal(web.version, pin.version);
  assert.equal(web.values.port, pin.port);
}

const entries = { base, core: [], products: expected.filter(product => !isCore(product)) };
console.log(JSON.stringify(entries[process.argv[2]]));
