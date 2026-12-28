import type { useT } from "../../../i18n";
import type { PluginParts, PluginRow } from "../../../types";

type Tr = ReturnType<typeof useT>;

/** A line of what a plugin starts, taken apart; null when it is not one of the two kinds. */
function programOf(line: string) {
  const [, kind, name, what] = /^(MCP server|hook) ([^:]+): ([\s\S]*)$/.exec(line) ?? [];
  return kind ? { hook: kind === "hook", name, what } : null;
}

/** One line of what a plugin starts; the line as sent is what the person agrees to, so only the display changes. */
export function programText(line: string, tr: Tr): string {
  const program = programOf(line);
  if (!program) return line;
  return tr(program.hook ? "web.plugins.program_hook" : "web.plugins.program_server", {
    name: program.name, what: program.what,
  });
}

/** The names Claude Code has for the moments that Wright names differently. */
const EVENTS: Record<string, string> = {
  SessionStart: "session_start", UserPromptSubmit: "user_prompt_submit", PreToolUse: "pre_tool_use",
  PostToolUse: "post_tool_use", PostToolUseFailure: "tool_failure", Stop: "agent_stop", SubagentStart: "subagent_start",
  SubagentStop: "subagent_stop", PreCompact: "pre_compact", PostCompact: "post_compact",
};

function whenOf(event: string, tr: Tr): string {
  const key = `web.plugins.when.${EVENTS[event] ?? event}`;
  const text = tr(key);
  return text === key ? tr("web.plugins.when.other", { event }) : text;
}

const RUNNERS = new Set(["node", "python", "python3", "bash", "sh", "zsh", "env", "uv", "uvx", "npx", "bunx", "bun", "deno", "run", "exec"]);

/** The file or package that a command is about; empty when a short name could mislead. */
export function programName(command: string): string {
  if (/[;&|`<>\n]|\$\(/.test(command)) return "";
  const words = (command.match(/"[^"]*"|'[^']*'|[^\s"']+/g) ?? []).map((word) => word.replace(/^["']|["']$/g, ""));
  if (words.some((word) => /^-[a-z]*[ce]$/.test(word))) return "";
  const names = words.filter((word) => !word.startsWith("-") && !/^\w+=/.test(word));
  const word = names.find((name) => !RUNNERS.has(name.split("/").at(-1) ?? "")) ?? names[0] ?? "";
  return word.startsWith("@") ? word : word.split(/[\\/]/).at(-1) ?? "";
}

/** The same in a few words: when, and which program. The whole command is shown beside it. */
export function programSummary(line: string, tr: Tr): string {
  const program = programOf(line);
  if (!program) return line;
  const { hook, name, what } = program;
  if (!hook && /^https?:\/\//.test(what)) return tr("web.plugins.connects", { where: what.split("/")[2] });
  const short = programName(what) || tr("web.plugins.a_command");
  return hook ? tr("web.plugins.runs_when", { when: whenOf(name, tr), what: short }) : tr("web.plugins.starts", { what: short });
}

export const PART_KINDS = ["skills", "mcp_servers", "agents", "commands", "language_servers", "hooks"] as const;
export type PartKind = (typeof PART_KINDS)[number];

export function counted(tr: Tr, key: string, count: number): string {
  return tr(count === 1 ? `${key}_one` : key, { count });
}

export function partsOfRow(plugin: PluginRow): PluginParts {
  const counts: PluginParts = {
    skills: plugin.skills.length - plugin.commands.length, commands: plugin.commands.length,
    agents: plugin.agents.length,
    mcp_servers: plugin.mcp_servers.length, language_servers: plugin.language_servers.length,
    hooks: plugin.programs.filter((line) => line.startsWith("hook ")).length,
  };
  return Object.fromEntries(Object.entries(counts).filter(([, count]) => count > 0));
}

export type Part = { name: string; title?: string; about?: string };

/** What a plugin brings, by kind; kinds it has nothing of are left out. */
export function partsOf(plugin: PluginRow, tr: Tr): { kind: PartKind; parts: Part[] }[] {
  const own = (id: string) => (id.startsWith(`${plugin.name}:`) ? id.slice(plugin.name.length + 1) : id);
  const told = (id: string): Part => ({ name: own(id), title: id, about: plugin.about[id] });
  const programs = plugin.programs.map(programOf);
  const servers = plugin.mcp_servers.map((name): Part => {
    const what = programs.find((program) => program && !program.hook && program.name === name)?.what ?? "";
    return { name, title: what, about: /^https?:/.test(what) ? what.split("/")[2] : programName(what) };
  });
  const events = programs.flatMap((program) => (program?.hook ? [whenOf(program.name, tr)] : []));
  const lists: Record<PartKind, Part[]> = {
    skills: plugin.skills.filter((id) => !plugin.commands.includes(id)).map(told),
    commands: plugin.commands.map((id) => ({ ...told(id), name: `/${id}` })),
    agents: plugin.agents.map(told), mcp_servers: servers,
    language_servers: plugin.language_servers.map((name) => ({ name })),
    hooks: [...new Set(events)].map((name) => ({ name })),
  };
  return PART_KINDS.map((kind) => ({ kind, parts: lists[kind] })).filter(({ parts }) => parts.length > 0);
}

export function limitsOf(plugin: PluginRow, tr: Tr): string[] {
  return [
    ...plugin.unsupported_hooks.map((reason) => tr("web.plugins.unsupported_hook", { reason })),
    ...plugin.problems.map((reason) => tr("web.plugins.unused", { reason })),
  ];
}
