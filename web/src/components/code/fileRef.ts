const KNOWN_EXTENSIONS = new Set([
  "ts", "tsx", "js", "jsx", "mjs", "cjs",
  "py", "pyi", "md", "mdx", "css", "scss", "html", "htm",
  "json", "jsonc", "jsonl", "yaml", "yml", "toml",
  "rs", "go", "sql", "sh", "bash", "zsh",
  "txt", "env", "ini", "cfg", "conf", "xml", "svg",
  "java", "kt", "swift", "c", "cc", "cpp", "h", "hpp",
  "rb", "php", "vue", "svelte",
  "png", "jpg", "jpeg", "gif", "webp", "csv", "tsv", "pdf", "docx", "xlsx", "pptx", "ipynb", "log", "diff", "patch",
]);

const KNOWN_FILENAMES = new Set([
  "dockerfile", "makefile", "readme", "license", "agents.md", "claude.md",
]);

const DISALLOWED_CHARS = /[\s|&;$<>*?"'`]/;
const SCHEME_PREFIX = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;
const IP_PATTERN = /^\d+\.\d+\.\d+\.\d+$/;
const VERSION_PATTERN = /^v?\d+\.\d+(?:\.\d+)+$/;

export type FileReference = {
  path: string;
  line?: number;
};

function stripFileScheme(raw: string): string {
  // Some models write the links of their own sandbox, such as `sandbox:/repo/out.csv`.
  if (/^sandbox:/i.test(raw)) return raw.replace(/^sandbox:(?:\/\/(?=\/))?/i, "");
  if (!raw.startsWith("file://")) return raw;
  const rest = raw.slice("file://".length);
  const path = rest.startsWith("/") ? rest : `/${rest.replace(/^[^/]*/, "")}`;
  try {
    return decodeURIComponent(path);
  } catch {
    return path;
  }
}

function splitLineSuffix(raw: string): FileReference {
  const hashMatch = raw.match(/#L(\d+)(?:-L?\d+)?$/);
  if (hashMatch) {
    return {
      path: raw.slice(0, hashMatch.index),
      line: Number(hashMatch[1]),
    };
  }
  const colonMatch = raw.match(/:(\d+)(?::\d+|[-–]\d+)?$/);
  if (colonMatch) {
    return {
      path: raw.slice(0, colonMatch.index),
      line: Number(colonMatch[1]),
    };
  }
  return { path: raw };
}

function looksLikeFilePath(path: string): boolean {
  if (!path || path.endsWith("/") || path === "." || path === "..") return false;
  if (IP_PATTERN.test(path) || VERSION_PATTERN.test(path)) return false;
  const base = path.split("/").pop() ?? "";
  if (!base || base === "." || base === "..") return false;
  const lower = base.toLowerCase();
  if (KNOWN_FILENAMES.has(lower)) return true;
  const dot = lower.lastIndexOf(".");
  if (dot <= 0 || dot === lower.length - 1) return false;
  const ext = lower.slice(dot + 1);
  return KNOWN_EXTENSIONS.has(ext) || path.includes("/");
}

/**
 * Pure syntactic parser for workspace file references (e.g. `src/app.ts:42`,
 * `src/app.ts:42-58`, `src/app.ts#L10`, `file:///repo/a.py#L3`, or `App.tsx`). Existence and
 * disambiguation are handled server-side by `/resolve-files`.
 */
export function parseFileReference(raw: string): FileReference | null {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > 400 || trimmed.startsWith("#")) return null;
  if (DISALLOWED_CHARS.test(trimmed)) return null;

  const withoutScheme = stripFileScheme(trimmed);
  if (!withoutScheme) return null;

  const { path: rawPath, line } = splitLineSuffix(withoutScheme);
  if (SCHEME_PREFIX.test(rawPath)) return null;
  const path = rawPath.replace(/^\.\//, "");
  if (!looksLikeFilePath(path)) return null;
  return line && line > 0 ? { path, line } : { path };
}

/** The address GitHub gives a heading, which tables of contents point to. */
export function headingSlug(text: string): string {
  return text.trim().toLowerCase().replace(/[^\p{L}\p{M}\p{N}\p{Pc}\- ]/gu, "").replace(/ /g, "-");
}

/** Whether the page can draw this file itself. */
export const isPicture = (path: string) => /\.(?:png|jpe?g|gif|webp|svg)$/i.test(path);

/**
 * The file a link points to, or null for a web address or a part of the page.
 * A link says that it is one, so any name counts, with spaces or in any language.
 * A bare name gets `./`: it is the file at the top, not any file of that name.
 */
export function parseFileLink(href: string): FileReference | null {
  const trimmed = href.trim();
  if (!trimmed || trimmed.length > 1000 || /^(?:#|\/\/|\/api\/)/.test(trimmed)) return null;
  // A part of the file, unlike a line of it, is not something the panel can go to.
  let target = stripFileScheme(trimmed).replace(/#(?!L\d).*$/, "");
  try {
    target = decodeURIComponent(target);
  } catch {
    // A percent sign of its own.
  }
  const { path: rawPath, line } = splitLineSuffix(target);
  if (SCHEME_PREFIX.test(rawPath) && !/^[a-zA-Z]:[\\/]/.test(rawPath)) return null;
  const clean = rawPath.replace(/^(?:\.\/)+/, "").replace(/\/+$/, "");
  if (!clean) return null;
  const path = clean.includes("/") ? clean : `./${clean}`;
  return line ? { path, line } : { path };
}
