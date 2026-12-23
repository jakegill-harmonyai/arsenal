import { createRequire } from "node:module";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const require = createRequire(import.meta.url);
const runtime = {
	react: "react",
	"react-dom": "react-dom",
	client: "react-dom/client",
	jsx: "react/jsx-runtime",
	compiler: "react/compiler-runtime",
};
const inputs = Object.fromEntries(Object.entries(runtime).map(([name, id]) => [name, "runtime:" + id]));

export default defineConfig({
	base: "/shell/",
	build: {
		outDir: "static/dist",
		rolldownOptions: {
			input: { main: "src/main.tsx", document: "src/document.css", ...inputs },
			preserveEntrySignatures: "strict",
		},
	},
	plugins: [
		react(),
		tailwindcss(),
		{
			name: "shell-runtime",
			resolveId(id) {
				if (id.startsWith("runtime:")) return "\0" + id;
			},
			load(id) {
				if (!id.startsWith("\0runtime:")) return;
				const specifier = id.slice("\0runtime:".length);
				const names = Object.keys(require(specifier)).filter((name) => !name.startsWith("__"));
				return "export { default, " + names.join(", ") + ' } from "' + specifier + '";';
			},
			generateBundle(_, bundle) {
				const entries = new Map();
				const styles: string[] = [];
				let documentStyle;
				const preloads: string[] = [];
				for (const chunk of Object.values(bundle)) {
					const url = "/shell/" + chunk.fileName;
					if (chunk.type === "chunk") {
						if (chunk.isEntry) entries.set(chunk.name, url);
						if (chunk.name !== "main" && chunk.name !== "document") preloads.push(url);
					} else if (chunk.names.includes("document.css")) documentStyle = url;
					else if (chunk.fileName.endsWith(".css")) styles.push(url);
				}
				if (!documentStyle) throw new Error("Missing document stylesheet");
				const imports = Object.fromEntries(Object.entries(runtime).map(([name, id]) => [id, entries.get(name)]));
				this.emitFile({
					type: "asset",
					fileName: "host.json",
					source: JSON.stringify({ entry: entries.get("main"), styles, documentStyle, preloads, imports }),
				});
			},
		},
	],
});
