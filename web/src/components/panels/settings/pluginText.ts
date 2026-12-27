import type { useT } from "../../../i18n";
import type { PluginRow } from "../../../types";

type Tr = ReturnType<typeof useT>;

/** One line of what a plugin starts; the line as sent is what the person agrees to, so only the display changes. */
export function programText(line: string, tr: Tr): string {
  const [, kind, name, what] = /^(MCP server|hook) ([^:]+): ([\s\S]*)$/.exec(line) ?? [];
  if (!kind) return line;
  return tr(kind === "hook" ? "web.plugins.program_hook" : "web.plugins.program_server", { name, what });
}

/** What a plugin brings, by kind; kinds it has nothing of are left out. */
export function partsOf(plugin: PluginRow) {
  const lists = [
    ["skills", plugin.skills.map((id) => `/${id}`)], ["agents", plugin.agents],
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

/** A category as its list writes it, in the page's language when it is a known one. */
export function categoryLabel(category: string, tr: Tr): string {
  const key = `web.plugins.category.${category || "other"}`;
  const label = tr(key);
  return label === key ? category : label;
}
