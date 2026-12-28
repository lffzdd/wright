import { defineConfig } from "vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = fileURLToPath(new URL(".", import.meta.url));

/** The script the console adds to the pages it shows: one file, as it runs before the page's own. */
export default defineConfig({
  publicDir: false,
  build: {
    outDir: resolve(rootDir, "../src/wright/interfaces/web/static/page"),
    emptyOutDir: true,
    lib: {
      entry: resolve(rootDir, "src/picker/main.ts"), formats: ["iife"], name: "wrightPicker", fileName: () => "picker.js",
    },
  },
});
