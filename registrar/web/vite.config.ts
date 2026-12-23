import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: 5187,
    proxy: {
      "/api": {
        target: process.env.REGISTRAR_API ?? "http://127.0.0.1:8017",
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
