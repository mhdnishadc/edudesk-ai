import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/v1": api,
      "/webhooks": api,
      "/healthz": api,
      "/readyz": api,
    },
  },
  build: { outDir: "dist", assetsDir: "assets", sourcemap: true },
});
