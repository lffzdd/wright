import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = fileURLToPath(new URL(".", import.meta.url));

// react-markdown is made of many small packages.
const MARKDOWN = new RegExp("node_modules/(?:react-markdown|remend|unified|bail|trough|devlop|vfile|parse5|entities|"
  + "(?:remark|rehype|mdast|hast|hastscript|micromark|unist|vfile|character|decode-named|property-information|"
  + "comma-separated|space-separated|web-namespaces|html-|style-to|inline-style|markdown-table|zwitch|ccount|"
  + "trim-lines|longest-streak|escape-string|estree-util|is-plain-obj|extend|@ungap)[^/]*)/");

/** Leaves out what no page asks for: diagrams drawn as text, and older formats of the formulas' fonts. */
const leaveOut: Plugin = {
  name: "leave-out",
  enforce: "pre",
  load: (id) => (/mermaid[\\/]dist[\\/]ascii[\\/]generated[\\/]loaders\.js$/.test(id) ? "export const ASCII_LOADERS = {};" : null),
  transform: (code, id) => (/katex\.min\.css$/.test(id)
    ? code.replace(/,url\([^)]+\.(?:woff|ttf)\) format\("[a-z]+"\)/g, "") : null),
};

/** The message box's editor styles itself with a <style> tag, which the page's security policy refuses. Its other
    way, a sheet made by a script, is allowed, but it only takes that inside a shadow root. */
const allowedStyles: Plugin = {
  name: "allowed-styles",
  enforce: "pre",
  transform: (code, id) => {
    if (!/style-mod[\\/]src[\\/]style-mod\.js/.test(id)) return null;
    const changed = code.replace("!root.head && root.adoptedStyleSheets", "root.adoptedStyleSheets");
    if (changed === code) throw new Error("style-mod has changed: see allowedStyles in vite.config.ts");
    return changed;
  },
};

export default defineConfig({
  plugins: [leaveOut, allowedStyles, react()],
  build: {
    outDir: resolve(rootDir, "../src/wright/interfaces/web/static"),
    emptyOutDir: true,
    // The page's security policy takes fonts from files only.
    assetsInlineLimit: (path) => path.endsWith(".woff2") ? false : undefined,
    rollupOptions: {
      // The console, and the page a phone opens from the relay.
      input: { index: resolve(rootDir, "index.html"), phone: resolve(rootDir, "phone.html") },
      output: {
        // Vendor code changes rarely; keeping it apart means a rebuild only
        // rewrites the small app chunk in the committed static bundle.
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react";
          if (MARKDOWN.test(id)) return "markdown";
          if (id.includes("@phosphor-icons")) return "icons";
          if (/node_modules\/(?:@codemirror|@lezer|@marijn|style-mod|w3c-keyname|crelt)\//.test(id)) return "editor";
          if (id.endsWith(".css") && !id.includes("/katex/")) return "vendor";
          // Anything else (e.g. code highlighting) is left to Rollup, so lazily
          // imported libraries stay out of the first load.
          return undefined;
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
    setupFiles: ["src/test-setup.ts"],
    // CI machines take several times as long as a computer someone works on.
    testTimeout: 20_000,
  },
});
