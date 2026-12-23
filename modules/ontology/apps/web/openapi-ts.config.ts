import { readFileSync } from "node:fs";
import { defineConfig } from "@hey-api/openapi-ts";

// Pydantic's Name-keyed dictionaries have a single pattern. Preserve their value types in TS.
const input = JSON.parse(readFileSync("../api/openapi.json", "utf8"), (_, schema) => {
  const values = schema?.patternProperties;
  if (values && Object.keys(values).length === 1 && !("additionalProperties" in schema)) {
    schema.additionalProperties = Object.values(values)[0];
    delete schema.patternProperties;
  }
  return schema;
});

// Keep the browser client read-only. The preview POST accepts a mapping and returns a sample.
for (const path of Object.keys(input.paths)) {
  const { get, post } = input.paths[path];
  if (get) input.paths[path] = { get };
  else if (path === "/ontology/bindings/preview" && post) input.paths[path] = { post };
  else delete input.paths[path];
}

export default defineConfig({
  input,
  output: "src/api/generated",
  plugins: ["@hey-api/client-fetch", "@tanstack/react-query"],
});
