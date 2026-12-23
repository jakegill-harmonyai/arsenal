import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { chromium } from "playwright-core";

const [mode, saved, pipeline, run] = process.argv.slice(2);
assert.equal(process.env.WORKSPACE_BUILD, "workspace-test");
const baseURL = "http://127.0.0.1:" + Number(process.env.WORKSPACE_PORT);
const browser = await chromium.launch(process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : { channel: "chrome" });
const page = await browser.newPage({ baseURL, locale: "en-US", viewport: { width: 1400, height: 860 } });
page.setDefaultTimeout(35000);
const button = (name) => page.getByRole("button", { name });
const click = (name) => page.getByRole("button", { name, exact: true }).click();

async function axis(name) {
  const from = await button(name).first().boundingBox();
  const to = await page.getByText("Drag from Columns", { exact: true }).first().boundingBox();
  assert(from && to);
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(from.x + 30, from.y - 20, { steps: 6 });
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 20 });
  await page.mouse.up();
}

async function chart(action) {
  const [response] = await Promise.all([
    page.waitForResponse((response) => {
      if (!response.url().endsWith("/runs/visual")) return false;
      const body = response.request().postDataJSON();
      return body.source?.table_name === pipeline && body.spec?.encoding?.y?.field === "exception_id";
    }),
    action(),
  ]);
  assert(response.ok(), "Chart failed with " + response.status());
  const result = await response.json();
  assert.equal(result.publication_runs[pipeline], Number(run));
  const values = result.datasets.main.values;
  const open = mode === "create" ? 2 : 1;
  assert.equal(values.length, 2);
  for (const [status, total] of [["open", open], ["resolved", 3-open]]) {
    assert(values.some(row => row.status === status && Object.values(row).includes(total)), JSON.stringify(values));
  }
  console.log("Verified Analytics chart for run", run, values);
}
try {
  if (mode === "create") {
    await page.goto("/analytics/reports");
    await page.getByText("New report", { exact: true }).click();
    await page.getByRole("textbox", { name: /report name/i }).fill("Shift exceptions " + run);
    await page.waitForURL(/\/analytics\/report\?canvas=[0-9]+$/);
    await click("Charts");
    await click("Bar");
    await button(/Shift exceptions/i).click();
    await button(/Exception id/i).waitFor();
    await axis(/Status/);
    await page.getByText("Drag from Columns", { exact: true }).waitFor();
    await chart(() => axis(/Exception id/i));
    const published = page.waitForResponse(response => response.url().endsWith("/publish"));
    await click("Publish");
    assert((await published).ok());
    console.log("Published report", new URL(page.url()).searchParams.get("canvas"));
    await writeFile(saved, page.url().replace("/analytics/", "/analytics/view/"));
  } else {
    const url = await readFile(saved, "utf8");
    assert.equal(new URL(url).origin, baseURL);
    await chart(() => page.goto(url));
  }
} catch (err) {
  console.error(page.url(), (await page.locator("body").innerText()).slice(-900));
  throw err;
} finally {
  await browser.close();
}
