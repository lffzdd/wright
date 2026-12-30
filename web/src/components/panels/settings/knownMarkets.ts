import type { Marketplace, MarketPlugin, PluginRow } from "../../../types";

/** Well-known lists of plugins, offered to be switched on. The first one is on from the start. */
export const KNOWN_MARKETS = [
  { name: "claude-plugins-official", source: "anthropics/claude-plugins-official" },
  { name: "claude-community", source: "anthropics/claude-plugins-community" },
  { name: "knowledge-work-plugins", source: "anthropics/knowledge-work-plugins" },
  { name: "openai-curated", source: "openai/plugins" },
  { name: "trailofbits", source: "trailofbits/skills" },
  { name: "superpowers-marketplace", source: "obra/superpowers-marketplace" },
] as const;

const [CLAUDE] = KNOWN_MARKETS;
/** Enough to choose from; the rest is one click away. */
const CHART = { popular: 8, anthropic: 6, openai: 6 };
export type Chart = keyof typeof CHART;

/**
 * The charts of the first page. Each comes from the lists themselves, so it changes when they do, and a plugin is in
 * the first that has it. ``all`` is ordered by installs; the list of OpenAI has no numbers and keeps its own order.
 */
export function chartsOf<T extends { plugin: MarketPlugin; market: Marketplace }>(
  all: T[],
): Array<{ id: Chart; items: T[] }> {
  const order = (item: T) => item.market.plugins.indexOf(item.plugin);
  const pools: Record<Chart, T[]> = {
    popular: all.filter(({ plugin }) => plugin.installs > 0),
    anthropic: all.filter(({ plugin, market }) => market.name === CLAUDE.name && plugin.author.startsWith("Anthropic")),
    openai: all.filter(({ market }) => market.name === "openai-curated").sort((a, b) => order(a) - order(b)),
  };
  const taken = new Set<string>();
  return (["popular", "anthropic", "openai"] as const).map((id) => {
    const items = pools[id].filter(({ plugin }) => !taken.has(plugin.name)).slice(0, CHART[id]);
    items.forEach(({ plugin }) => taken.add(plugin.name));
    return { id, items };
  }).filter(({ items }) => items.length > 0);
}

export function marketTitle(name: string, tr: (key: string) => string): string {
  return KNOWN_MARKETS.some((market) => market.name === name) ? tr(`web.plugins.known.${name}`) : name;
}

type Tr = (key: string) => string;

/** What a plugin is for. The most used ones have a short text of ours, in the language of the page. */
export function aboutPlugin(plugin: Pick<MarketPlugin, "name" | "description">, market: string, tr: Tr): string {
  const key = `web.plugins.about.${plugin.name}`;
  const own = market === CLAUDE.name ? tr(key) : key;
  return own === key ? plugin.description : own;
}

const marketOf = (plugin: PluginRow) => KNOWN_MARKETS.find((market) => market.source === plugin.source)?.name ?? "";

export const aboutInstalled = (plugin: PluginRow, tr: Tr) => aboutPlugin(plugin, marketOf(plugin), tr);

/** A version, and the list, repository or folder it came from. */
export function versionAndSource(plugin: PluginRow, tr: Tr): string {
  const market = marketOf(plugin);
  return [plugin.version, market ? marketTitle(market, tr) : plugin.source].filter(Boolean).join(" · ");
}
