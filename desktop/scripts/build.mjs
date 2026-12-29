import { build } from "esbuild";

const shared = { bundle: true, platform: "node", target: "node22", external: ["electron"], logLevel: "warning" };
await build({ ...shared, entryPoints: ["src/main.ts"], outfile: "dist/main.mjs", format: "esm",
  banner: { js: "import { createRequire } from 'node:module'; const require = createRequire(import.meta.url);" } });
await build({ ...shared, entryPoints: { preload: "src/preload.ts" }, outdir: "dist",
  outExtension: { ".js": ".cjs" }, format: "cjs" });
