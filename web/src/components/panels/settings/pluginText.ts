import type { useT } from "../../../i18n";
import type { PluginParts, PluginRow } from "../../../types";

type Tr = ReturnType<typeof useT>;

/** One line of what a plugin starts; the line as sent is what the person agrees to, so only the display changes. */
export function programText(line: string, tr: Tr): string {
  const [, kind, name, what] = /^(MCP server|hook) ([^:]+): ([\s\S]*)$/.exec(line) ?? [];
  if (!kind) return line;
  return tr(kind === "hook" ? "web.plugins.program_hook" : "web.plugins.program_server", { name, what });
}

export const PART_KINDS = ["skills", "mcp_servers", "agents", "commands", "language_servers", "hooks"] as const;
export type PartKind = (typeof PART_KINDS)[number];

export function counted(tr: Tr, key: string, count: number): string {
  return tr(count === 1 ? `${key}_one` : key, { count });
}

/** "14 skills · 1 MCP server"; how many hooks there are says little. */
export function partsLine(parts: PluginParts, tr: Tr): string {
  return PART_KINDS.filter((kind) => parts[kind])
    .map((kind) => counted(tr, `web.plugins.part.${kind}`, parts[kind] ?? 0)).join(" · ");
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

/** What a plugin brings, by kind; kinds it has nothing of are left out. */
export function partsOf(plugin: PluginRow) {
  const lists = [
    ["skills", plugin.skills.filter((id) => !plugin.commands.includes(id)).map((id) => `/${id}`)],
    ["commands", plugin.commands.map((id) => `/${id}`)], ["agents", plugin.agents],
    ["servers", plugin.mcp_servers], ["language_servers", plugin.language_servers],
  ] as const;
  return lists.filter(([, values]) => values.length > 0);
}

export function limitsOf(plugin: PluginRow, tr: Tr): string[] {
  return [
    ...plugin.unsupported_hooks.map((reason) => tr("web.plugins.unsupported_hook", { reason })),
    ...plugin.problems.map((reason) => tr("web.plugins.unused", { reason })),
  ];
}
