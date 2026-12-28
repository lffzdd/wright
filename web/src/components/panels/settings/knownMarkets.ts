import type { MarketPlugin, PluginRow } from "../../../types";

/** Well-known lists of plugins, offered to be switched on. The first one is on from the start. */
export const KNOWN_MARKETS = [
  { name: "claude-plugins-official", source: "anthropics/claude-plugins-official" },
  { name: "claude-community", source: "anthropics/claude-plugins-community" },
  { name: "knowledge-work-plugins", source: "anthropics/knowledge-work-plugins" },
  { name: "openai-curated", source: "openai/plugins" },
  { name: "trailofbits", source: "trailofbits/skills" },
  { name: "superpowers-marketplace", source: "obra/superpowers-marketplace" },
] as const;

/** Chosen by hand from the official list: widely used, each good at one thing, and working in Wright. */
export const FEATURED = {
  market: "claude-plugins-official",
  names: ["superpowers", "context7", "frontend-design", "playwright", "code-review", "figma"],
};

export function marketTitle(name: string, tr: (key: string) => string): string {
  return KNOWN_MARKETS.some((market) => market.name === name) ? tr(`web.plugins.known.${name}`) : name;
}

type Tr = (key: string) => string;

/** What a plugin is for. The featured and most used ones have a short text of ours, in the language of the page. */
export function aboutPlugin(plugin: Pick<MarketPlugin, "name" | "description">, market: string, tr: Tr): string {
  const key = `web.plugins.about.${plugin.name}`;
  const own = market === FEATURED.market ? tr(key) : key;
  return own === key ? plugin.description : own;
}

const marketOf = (plugin: PluginRow) => KNOWN_MARKETS.find((market) => market.source === plugin.source)?.name ?? "";

export const aboutInstalled = (plugin: PluginRow, tr: Tr) => aboutPlugin(plugin, marketOf(plugin), tr);

/** A version, and the list, repository or folder it came from. */
export function versionAndSource(plugin: PluginRow, tr: Tr): string {
  const market = marketOf(plugin);
  return [plugin.version, market ? marketTitle(market, tr) : plugin.source].filter(Boolean).join(" · ");
}
