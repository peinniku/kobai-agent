import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.KOBAI_API_URL ?? "http://localhost:8000";
const sim = process.env.KOBAI_SIM_URL ?? "http://localhost:8100";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // 最初に読むのはホームと案件の画面だけ（ほかは開くときに読む）。大半は React 本体で、gzip で約 190 kB
  build: { chunkSizeWarningLimit: 700 },
  server: {
    port: 5173,
    proxy: { "/api": { target: api, changeOrigin: true }, "/sim/api": { target: sim, changeOrigin: true } },
  },
  // 本番の束を手元で配る（vite preview）。Cloudflare のトンネル（*.trycloudflare.com）から開けるように
  preview: {
    port: 4173,
    allowedHosts: [".trycloudflare.com"],
    proxy: { "/api": { target: api, changeOrigin: true }, "/sim/api": { target: sim, changeOrigin: true } },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
  },
});
