// Optional adapter for a product's build: run from the web package with its own Vite dependencies.
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { releaseManifest } from "./manifest.ts";

const require = createRequire(resolve("package.json"));
const { build } = require("vite");
const { esmExternalRequirePlugin } = require("rolldown/plugins");
const external = [
  "react",
  "react/jsx-runtime",
  "react/compiler-runtime",
  "react-dom",
  "react-dom/client",
];
const definition = JSON.parse(await readFile("hosted/release.json", "utf8"));
const { id, version, entry } = definition;
if (
  typeof id !== "string" ||
  typeof version !== "string" ||
  !/^[a-z][a-z0-9-]*$/.test(id) ||
  !/^[a-zA-Z0-9][a-zA-Z0-9._+-]*$/.test(version)
) {
  throw new Error("Invalid hosted product ID or version");
}
const outDir = "dist/hosted";
await build({
  mode: "hosted",
  logLevel: "warn",
  base: "/products/" + id + "/",
  build: {
    outDir,
    manifest: true,
    // Let the host remove all product styles on unmount, including CSS
    // that Vite would otherwise link when loading lazy chunks.
    cssCodeSplit: false,
    rolldownOptions: {
      input: entry,
      preserveEntrySignatures: "strict",
      plugins: [esmExternalRequirePlugin({ external })],
    },
  },
});
const manifest = JSON.parse(
  await readFile(resolve(outDir, ".vite/manifest.json"), "utf8"),
);
const release = releaseManifest(definition, manifest);
const directory = resolve(outDir, "releases", id);
await mkdir(directory, { recursive: true });
await writeFile(
  resolve(directory, version + ".json"),
  JSON.stringify(release, null, 2) + "\n",
);
