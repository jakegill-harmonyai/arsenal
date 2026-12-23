import { readFile } from "node:fs/promises";

export async function inspectionDashboard() {
  const canvas = JSON.parse(await readFile(new URL("../dashboards/inspections.json", import.meta.url), "utf8"));
  canvas.title = "Inspection failures by mapped input";
  for (const element of canvas.elements) element.source.table_name = "quality.inspection_summary@1";
  return canvas;
}
