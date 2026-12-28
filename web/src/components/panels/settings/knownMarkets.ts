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
