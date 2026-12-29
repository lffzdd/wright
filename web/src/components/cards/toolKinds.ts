import { ArrowsClockwise, ArrowsSplit, BookOpen, Brain, ChatCircleDots, Eye, FilePlus, FolderSimple, Globe, ListChecks, MagnifyingGlass, PencilSimple, TerminalWindow, Wrench, type Icon as PhosphorIcon } from "@phosphor-icons/react";

/** Display titles aligned with backend tool names where possible. */
const REFERENCE_TOOL_LABELS: Record<string, string> = {
  read: "Read", read_file: "Read",
  grep: "Grep", ripgrep: "Grep",
  glob: "Glob", glob_file_search: "Glob",
  write: "Write", write_file: "Write",
  edit: "Edit", edit_file: "Edit", apply_patch: "Edit", search_replace: "Edit",
  shell: "Shell", bash: "Shell", run_command: "Shell", execute_command: "Shell",
  code_lookup: "Lookup",
  ls: "List", list_dir: "List", list_directory: "List",
};

/** "web_fetch" -> "WebFetch": the tool's name as a short title. */
export function toolLabel(name: string): string {
  const key = name.toLowerCase();
  if (REFERENCE_TOOL_LABELS[key]) return REFERENCE_TOOL_LABELS[key];
  if (/^read[_-]/.test(key)) return "Read";
  if (/^write[_-]/.test(key)) return "Write";
  if (/glob/.test(key)) return "Glob";
  if (/grep/.test(key)) return "Grep";
  return name.split(/[_\-\s]+/).filter(Boolean).map((part) => part[0].toUpperCase() + part.slice(1)).join("");
}

/** The title of a built-in tool; one from an MCP server keeps the name its rules use. */
export const shownTool = (name: string) => name.startsWith("mcp__") ? name : toolLabel(name);

const BUILTIN_TOOL_KEYS: Record<string, string> = {
  read: "read", read_file: "read",
  edit: "edit", edit_file: "edit", apply_patch: "edit", search_replace: "edit", strreplace: "edit",
  write: "write", write_file: "write",
  shell: "shell", bash: "shell", run_command: "shell", execute_command: "shell",
  grep: "grep", ripgrep: "grep",
  glob: "glob", glob_file_search: "glob",
  ls: "list", list_dir: "list", list_directory: "list",
  code_lookup: "lookup",
  update_plan: "update_plan", plan: "update_plan",
  web_search: "web_search", web_fetch: "web_fetch", http_request: "http_request",
  submit_result: "submit_result", report_findings: "report_findings", suggest_blocks: "suggest_blocks",
  suggest_instructions: "suggest_instructions", generate_image: "generate_image",
  spawn_agent: "spawn_agent", message_agent: "message_agent", merge_agent: "merge_agent", ask_user: "ask_user",
  memory_search: "memory_search", search_memory: "memory_search",
  memory_save: "memory_save", save_memory: "memory_save",
  memory_delete: "memory_delete", delete_memory: "memory_delete",
  knowledge_search: "knowledge_search", search_knowledge: "knowledge_search",
};

/** Localized built-in tool title for the timeline; MCP and unknown tools keep their canonical names. */
export function localizedToolLabel(name: string, tr: (key: string) => string): string {
  if (name.startsWith("mcp__")) return name;
  const key = name.toLowerCase();
  const mapped = BUILTIN_TOOL_KEYS[key];
  if (mapped) return tr(`web.tool_name.${mapped}`);
  if (/^read[_-]/.test(key)) return tr("web.tool_name.read");
  if (/^write[_-]/.test(key)) return tr("web.tool_name.write");
  if (/glob/.test(key)) return tr("web.tool_name.glob");
  if (/grep/.test(key)) return tr("web.tool_name.grep");
  if (/^browser_/.test(key)) return tr("web.tool_name.browser");
  return toolLabel(name);
}

/** Directory-listing tools: `ls`, plus the legacy `list_directory` in older sessions. */
export function isDirectoryTool(name: string): boolean {
  return name.toLowerCase() === "ls" || /directory/i.test(name);
}

/** Reference `TOOLS[].compact` + default-open kind (`read` | `grep` | `glob` | `edit` | `write` | `shell`). */
export function referenceToolKind(name: string, kind?: string): string {
  const key = name.toLowerCase();
  const family = toolFamily(name, kind);
  if (/^write/.test(key) || key === "write_file") return "write";
  if (family === "edit") return "edit";
  if (family === "shell") return "shell";
  if (/glob/.test(key)) return "glob";
  if (key === "code_lookup") return "grep";
  if (/grep/.test(key) || (family === "read" && /search/.test(key))) return "grep";
  if (family === "read" && (key.startsWith("read") || isDirectoryTool(key))) return isDirectoryTool(key) && !/glob/.test(key) ? "glob" : "read";
  if (isDirectoryTool(key)) return "glob";
  return "tool";
}

export function referenceToolCompact(kind: string): boolean {
  return kind === "read" || kind === "grep" || kind === "glob";
}

export function toolFamily(name: string, kind?: string): "shell" | "edit" | "read" | "tool" {
  const normalized = name.toLowerCase();
  if (kind === "shell" || normalized === "execute_command" || normalized === "shell") return "shell";
  if (kind === "edit" || ["write", "edit", "notebook_edit", "write_file", "edit_file", "search_replace", "apply_patch", "strreplace"].includes(normalized)) return "edit";
  if (kind === "tool" && (normalized.startsWith("read") || isDirectoryTool(normalized) || normalized === "grep")) return "read";
  if (normalized.startsWith("read") || isDirectoryTool(normalized)) return "read";
  return "tool";
}

export type StepCategory = "directories" | "reads" | "searches" | "web" | "browser" | "commands" | "background" | "edits" | "memory" | "plans" | "tools";

/** What kind of work a tool call does, for its colour and the group summary. */
export function toolCategory(name: string, kind?: string): StepCategory {
  const family = toolFamily(name, kind);
  if (family === "shell") return "commands";
  if (family === "edit") return "edits";
  const lowered = name.toLowerCase();
  if (lowered.startsWith("web_") || lowered.startsWith("http")) return "web";
  // Most often a page of this computer, so it is not "the web".
  if (lowered.startsWith("browser_")) return "browser";
  // Follow-ups on a background command: shell_output, shell_kill, list_commands (and older names).
  if (lowered.startsWith("shell_") || /_commands?$/.test(lowered)) return "background";
  // Memory and knowledge lookups are recall, not code search, even when named "search_*".
  if (/memory|episode|knowledge|commitment/.test(lowered)) return "memory";
  if (lowered.includes("plan")) return "plans";
  if (isDirectoryTool(lowered)) return "directories";
  if (/grep|glob|search|code_lookup/.test(lowered)) return "searches";
  if (lowered.startsWith("read")) return "reads";
  return "tools";
}

export function toolIcon(name: string, category: StepCategory, refKind?: string): PhosphorIcon {
  const lowered = name.toLowerCase();
  if (refKind === "write") return FilePlus;
  if (refKind === "edit") return PencilSimple;
  if (refKind === "shell") return TerminalWindow;
  if (refKind === "read") return Eye;
  if (refKind === "grep") return MagnifyingGlass;
  if (refKind === "glob") return FolderSimple;
  switch (category) {
    case "commands":
    case "background": return TerminalWindow;
    case "edits": return /^write/.test(lowered) ? FilePlus : PencilSimple;
    case "web":
    case "browser": return Globe;
    case "memory": return lowered.includes("knowledge") ? BookOpen : Brain;
    case "plans": return ListChecks;
    case "directories": return FolderSimple;
    case "searches": return /glob/.test(lowered) ? FolderSimple : MagnifyingGlass;
    case "reads": return Eye;
    default:
      if (lowered === "spawn_agent") return ArrowsSplit;
      if (lowered === "ask_user") return ChatCircleDots;
      if (lowered.includes("loop")) return ArrowsClockwise;
      return Wrench;
  }
}

/** A shell call's exit status, from its result or, before the result, its live data. */
export function exitCode(result: Record<string, unknown> | null | undefined, data: unknown): number | null {
  const source = result ?? (data && typeof data === "object" ? data as Record<string, unknown> : null);
  if (!source) return null;
  const value = source.returncode ?? source.exit_code ?? source.exitCode;
  return typeof value === "number" ? value : null;
}

/** The card's heading gives the exit code, so the line the engine puts before the output is left out. */
export function withoutExitLine(body: string, code: number): string {
  const [first, ...rest] = body.split("\n");
  return first.trim() === `Command exited with code ${code}` ? rest.join("\n") : body;
}
