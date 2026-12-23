import { readFileSync } from "node:fs";

const { products } = JSON.parse(readFileSync(new URL("./application.json", import.meta.url)));
const selected = process.argv[2] === "products"
  ? products
  : products.filter(({ id }) => id === "ontology" || id === "registrar");
console.log(JSON.stringify(selected.map(product => ({
  ...product, service: product.id + "-web", port: 8080,
}))));
