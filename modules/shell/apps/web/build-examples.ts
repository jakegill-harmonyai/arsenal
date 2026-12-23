import { mkdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { build } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import type { ProductDefinition } from "../sdk/index.ts";
import { releaseManifest } from "../sdk/manifest.ts";

const products: ProductDefinition[] = [
	{
		id: "assets",
		version: "1.0.0",
		entry: "examples/assets/index.tsx",
		routes: [{ id: "inventory", path: "", title: "Asset register", layout: "standard" }],
	},
	{
		id: "inspections",
		version: "1.0.0",
		entry: "examples/inspections/index.tsx",
		routes: [
			{ id: "history", path: "", title: "Inspections", layout: "standard", page: "examples/inspections/history.tsx" },
			{
				id: "record",
				path: "/record",
				subpaths: true,
				title: "Inspection record",
				layout: "fullscreen",
				page: "examples/inspections/record.tsx",
			},
		],
	},
];

for (const product of products) {
	const outDir = resolve("../../.local/products", product.id);
	await build({
		configFile: false,
		plugins: [react(), tailwindcss()],
		base: "/products/" + product.id + "/",
		build: {
			outDir,
			emptyOutDir: false,
			manifest: true,
			rolldownOptions: {
				input: product.entry,
				preserveEntrySignatures: "strict",
				external: ["react", "react/jsx-runtime", "react-dom", "react-dom/client"],
			},
		},
	});
	const vite = JSON.parse(await readFile(resolve(outDir, ".vite/manifest.json"), "utf8"));
	const release = releaseManifest(product, vite);
	const dir = resolve("../../.local/releases", product.id);
	await mkdir(dir, { recursive: true });
	await writeFile(resolve(dir, product.version + ".json"), JSON.stringify(release, null, 2) + "\n");
}
