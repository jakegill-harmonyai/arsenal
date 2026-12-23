import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { inspectionDashboard } from "../../examples/inputs/dashboard.mjs";

const port = process.env.WORKSPACE_PORT;
assert(process.env.WORKSPACE_BUILD === "workspace-test" && port && port !== "5391");
const base = "http://127.0.0.1:" + port;
const analytics = process.env.TEST_ANALYTICS_PORT
  ? "http://127.0.0.1:" + process.env.TEST_ANALYTICS_PORT + "/analytics"
  : base + "/products/analytics/api/analytics";
const browser = await chromium.launch(process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" });
const page = await browser.newPage();
const click = name => page.getByRole("button", { name, exact: true }).click();
const field = name => page.getByLabel("Field for " + name, { exact: true });
const errors = [];
page.on("pageerror", error => errors.push(error.message));
page.setDefaultTimeout(12000);
async function save() {
  await click("Review changes");
  await click("Save Contract");
  await page.getByRole("dialog").waitFor({state: "hidden"});
}
const alias = "quality.inspection_summary@1";
try {
  await page.goto(base + (process.env.TEST_ANALYTICS_PORT ? "/" : "/registrar"));
  await click("Analytics");
  await click("Open Contract");
  await page.getByRole("tab", {name: "Inputs"}).click();
  await click("Import requirements");
  await page.getByLabel("Requirements file").setInputFiles(fileURLToPath(new URL("../../examples/inputs/inspection-failures.json", import.meta.url)));
  await click("Apply to draft");
  await click("Map " + alias);
  await page.getByLabel("Resource for inspection_summary").selectOption("failures_by_site@1");
  await field("failed_inspections").selectOption("failed_checks");
  await page.getByText(/failed_inspections requires grain inspections/).waitFor();
  assert(await page.getByRole("button", {name: "Review changes"}).isDisabled());
  for (const name of ["site", "failed_inspections", "failed_checks", "checks_with_open_work"]) await field(name).selectOption(name);
  await click("Preview mapping");
  await page.getByRole("dialog").getByRole("cell").first().waitFor();
  await page.keyboard.press("Escape");
  await save();
  await page.getByText("Ready", {exact: true}).waitFor();
  await page.reload();
  await page.getByText(alias, {exact: true}).waitFor();
  const dashboard = await inspectionDashboard();
  async function render({source, spec}) {
    return fetch(analytics + "/runs/visual", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({source, spec}), signal: AbortSignal.timeout(30000),
    });
  }
  for (const element of dashboard.elements) {
    const response = await render(element);
    assert(response.ok, (await response.text()).slice(0, 500));
  }
  await click("Map " + alias);
  await click("Unbind");
  await page.getByText("Incomplete", {exact: true}).waitFor();
  await save();
  assert.equal((await render(dashboard.elements[0])).status, 404);
  await click("Edit requirements");
  await click("Remove requirements");
  await save();
  assert.deepEqual(errors, []);
  console.log("Mapped preview, reload, " + dashboard.elements.length + " Analytics visuals and withdrawal passed.");
} catch (error) {
  console.error(page.url(), (await page.locator("body").innerText()).slice(-1000));
  throw error;
} finally {
  await browser.close();
}
