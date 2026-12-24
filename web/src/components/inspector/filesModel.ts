export type TreeEntry = { name: string; path: string; kind: string; size?: number | null; ignored?: boolean };
export type AccessedFile = {
  path: string; access?: string; call_id?: string; tool?: string;
  tools?: Record<string, number>; last_calls?: Record<string, string>;
  /** Every call per tool, oldest first. */
  calls?: Record<string, string[]>;
};

export const splitPath = (path: string) => {
  const index = path.replace(/\/+$/, "").lastIndexOf("/");
  return index < 0 ? { dir: "", name: path } : { dir: path.slice(0, index + 1), name: path.slice(index + 1) };
};
const dirFirst = (entry: TreeEntry) => entry.kind === "dir" ? 0 : 1;
export const sortEntries = (entries: TreeEntry[]) =>
  [...entries].sort((a, b) => dirFirst(a) - dirFirst(b) || a.name.localeCompare(b.name));

/** Cache and tool folders that are hidden unless the user asks to see them. */
export const CACHE_NAMES = new Set([
  ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache", ".parcel-cache", ".turbo", ".next", ".specstory", ".DS_Store",
]);
export const isCachePath = (path: string) => path.split("/").some((part) => CACHE_NAMES.has(part));
/** Directories from the root down to `path`; `includeSelf` adds the path itself. */
export const chainOf = (path: string, includeSelf: boolean) => {
  const parts = path.split("/").filter(Boolean);
  const count = includeSelf ? parts.length : parts.length - 1;
  return Array.from({ length: Math.max(0, count) }, (_, index) => parts.slice(0, index + 1).join("/"));
};


/** Last suffix, or the name of a dotfile (`.gitignore` → gitignore). `.env*` stays env. */
export const extOf = (name: string) => {
  const lower = name.toLowerCase();
  if (/^\.env($|\.)/.test(lower)) return "env";
  if (name.startsWith(".")) {
    const rest = name.slice(1);
    return rest.includes(".") ? rest.split(".").pop()!.toLowerCase() : rest;
  }
  return name.includes(".") ? name.split(".").pop()!.toLowerCase() : "";
};
export const EXT_GROUPS: Record<string, string> = {
  ts: "code", tsx: "code", js: "code", jsx: "code", py: "code", go: "code", rs: "code", java: "code", kt: "code", swift: "code",
  c: "code", cc: "code", cpp: "code", h: "code", rb: "code", sh: "code",
  css: "style", scss: "style", less: "style", html: "style",
  md: "doc", mdx: "doc", txt: "doc", rst: "doc", pdf: "doc",
  json: "config", yaml: "config", yml: "config", toml: "config", ini: "config", lock: "config", env: "config", cfg: "config", xml: "config",
  gitignore: "config", gitattributes: "config", gitmodules: "config", editorconfig: "config", dockerignore: "config",
  npmrc: "config", nvmrc: "config", prettierrc: "config", eslintrc: "config", babelrc: "config", envrc: "config",
  cursorindexingignore: "config",
  png: "image", jpg: "image", jpeg: "image", gif: "image", svg: "image", webp: "image", ico: "image",
};

/**
 * What the session did to a path, from the strongest tool used on it: any edit
 * or write is MOD, then READ, GREP, LIST. Older payloads without per-tool
 * counts fall back to the last tool and the access kind.
 */
const ACCESS_TAGS: Array<{ kind: string; tools: string[] }> = [
  // Current names first; the legacy names still appear in older sessions' data.
  { kind: "modified", tools: ["edit", "write", "notebook_edit", "edit_file", "write_file"] },
  { kind: "read", tools: ["read", "read_file"] },
  { kind: "search", tools: ["grep", "code_lookup"] },
  { kind: "list", tools: ["ls", "glob", "list_directory"] },
];
export const accessKind = (file: AccessedFile) => {
  const listed = Object.keys(file.tools ?? {});
  const used = listed.length || !file.tool ? listed : [file.tool];
  if (file.access === "write") return ACCESS_TAGS[0];
  return ACCESS_TAGS.find((tag) => tag.tools.some((tool) => used.includes(tool)))
    ?? (file.access === "list" ? ACCESS_TAGS[3] : ACCESS_TAGS[1]);
};
/** The call behind a file's use: the latest call of its strongest tool (an edit, not a later read). */
export const usageCallId = (file: AccessedFile) => {
  const tag = accessKind(file);
  const latest = Object.entries(file.last_calls ?? {}).filter(([tool]) => tag.tools.includes(tool)).pop();
  return latest?.[1] ?? file.call_id;
};
/** A tool name, with a count when it ran more than once. */
export const toolRuns = (tool: string, count: number) => count > 1 ? `${tool} ×${count}` : tool;
/** "read ×2 · edit" — each tool once, with a count when it ran more than once. */
export const toolSummary = (file: AccessedFile) => {
  const tools = Object.entries(file.tools ?? {});
  if (!tools.length) return file.tool ?? "";
  return tools.map(([tool, count]) => toolRuns(tool, count)).join(" · ");
};
/** Whether the session did real work on a path; a bare `ls` of a folder is not worth a row. */
export const isWorkUse = (file: AccessedFile) => file.access !== "list" && accessKind(file).kind !== "list";
const statusLetter = (status: string) => status.trim().replace("??", "?").charAt(0).toUpperCase() || "?";
export const treeKind = (status: string) => {
  const letter = statusLetter(status);
  if (letter === "A" || letter === "?" || letter === "U") return "new";
  return letter === "D" ? "del" : "mod";
};
export const treeLetter = (status: string) => status.trim()[0] === "?" ? "A" : statusLetter(status);
/** Absolute path for tooltips, so a hover adds the location instead of repeating the name. */
export const absolutePath = (path: string, root?: string) => {
  const base = (root ?? "").replace(/\\/g, "/").replace(/\/+$/, "");
  const normalized = path.replace(/\\/g, "/");
  if (!base || normalized.startsWith("/") || /^[A-Za-z]:\//.test(normalized)) return path;
  return /^\.?\/?$/.test(normalized) ? base : `${base}/${normalized.replace(/^\.\//, "")}`;
};

/** A project root with forward slashes and no trailing slash, for comparing roots. */
export const normalizeRoot = (path: string) => path.replace(/\\/g, "/").replace(/\/+$/, "");

/** A path relative to the project, or null when it lies outside it. */
export function projectRelative(path: string, root?: string): string | null {
  const normalized = path.replace(/\\/g, "/");
  const absolute = normalized.startsWith("/") || /^[A-Za-z]:\//.test(normalized);
  if (!absolute) return normalized.split("/").includes("..") ? null : normalized;
  const base = normalizeRoot(root ?? "");
  if (base && normalized.startsWith(`${base}/`)) return normalized.slice(base.length + 1);
  return null;
}

/**
 * The session's file uses, keyed by their path relative to the project when it
 * lies inside it. An absolute and a relative spelling of one file merge: the
 * later access wins, but a write and tool counts carry over.
 */
export function mergeAccessed(files: Array<AccessedFile & { count?: number }>, root?: string | null) {
  const byPath = new Map<string, AccessedFile>();
  const counts: Record<string, number> = {};
  for (const file of files) {
    const path = projectRelative(file.path, root ?? undefined) ?? file.path;
    counts[path] = (counts[path] ?? 0) + (file.count ?? 1);
    const previous = byPath.get(path);
    const tools = { ...(previous?.tools ?? {}) };
    for (const [name, count] of Object.entries(file.tools ?? {})) tools[name] = (tools[name] ?? 0) + count;
    // Re-inserted so the map keeps the order of each path's latest use.
    byPath.delete(path);
    const lastCalls = { ...(previous?.last_calls ?? {}) };
    for (const [name, callId] of Object.entries(file.last_calls ?? {})) {
      delete lastCalls[name];
      lastCalls[name] = callId;
    }
    const calls: Record<string, string[]> = { ...(previous?.calls ?? {}) };
    for (const [name, ids] of Object.entries(file.calls ?? {})) calls[name] = [...(calls[name] ?? []), ...ids];
    const access = previous?.access === "write" ? "write" : file.access;
    byPath.set(path, { ...file, path, tools, last_calls: lastCalls, calls, access });
  }
  return { files: [...byPath.values()], counts };
}
