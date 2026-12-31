import type { Plugin } from "vite";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { renameSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = fileURLToPath(new URL(".", import.meta.url));
const outDir = resolve(rootDir, "dist-demo");

const leaveOut: Plugin = {
  name: "leave-out",
  enforce: "pre",
  load: (id) => (
    /mermaid[\\/]dist[\\/]ascii[\\/]generated[\\/]loaders\.js$/.test(id)
      ? "export const ASCII_LOADERS = {};"
      : null
  ),
  transform: (code, id) => (
    /katex\.min\.css$/.test(id)
      ? code.replace(/,url\([^)]+\.(?:woff|ttf)\) format\("[a-z]+"\)/g, "")
      : null
  ),
};

/** Cloudflare Static Assets serves index.html at `/`, so promote demo.html after build. */
const promoteDemoIndex: Plugin = {
  name: "promote-demo-index",
  closeBundle() {
    const built = resolve(outDir, "demo.html");
    const target = resolve(outDir, "index.html");
    if (existsSync(built)) renameSync(built, target);
  },
};

export default defineConfig({
  plugins: [leaveOut, react(), promoteDemoIndex],
  publicDir: resolve(rootDir, "demo-data"),
  build: {
    outDir,
    emptyOutDir: true,
    assetsInlineLimit: (path) => (path.endsWith(".woff2") ? false : undefined),
    rollupOptions: {
      input: { index: resolve(rootDir, "demo.html") },
    },
  },
});
