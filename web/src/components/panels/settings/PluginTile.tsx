import { useT } from "../../../i18n";
import { formatTokens } from "../../../numbers";
import type { MarketPlugin, PluginParts } from "../../../types";
import { Tag } from "../capability";
import { marketTitle } from "./knownMarkets";
import { partsLine } from "./pluginText";
import type { Listed } from "./useMarketplaces";
import type { PluginInstall } from "./usePluginInstall";

/**
 * The first letter of a plugin or server. Lists seldom have pictures, and Wright does not load any from other sites.
 */
export function LetterTile({ name }: { name: string }) {
  const letter = /[\p{L}\p{N}]/u.exec(name)?.[0] ?? "?";
  return <span className="letter-tile" aria-hidden="true">{letter.toUpperCase()}</span>;
}

/** Who made it and how often it was installed, as far as the list says. */
export function useListingFacts() {
  const tr = useT();
  return (plugin: MarketPlugin, market = "") => [
    plugin.author, plugin.installs > 0 && tr("web.plugins.installs", { count: formatTokens(plugin.installs) }),
    market && marketTitle(market, tr),
  ].filter(Boolean).join(" · ");
}

export function MarketCard({ item: { plugin, market }, parts, several, install }: {
  item: Listed; parts: PluginParts | null; several: boolean; install: PluginInstall;
}) {
  const tr = useT();
  const facts = useListingFacts();
  const origin = { source: market.source, name: plugin.name };
  // It was read, and Wright can use nothing of it.
  const empty = parts !== null && !Object.keys(parts).length;
  const closed = Boolean(plugin.unavailable) || empty;
  const why = plugin.unavailable ? tr("web.plugins.unavailable_hint", { kind: plugin.unavailable }) : tr("web.plugins.nothing_usable");
  const side = () => {
    if (plugin.installed) return <Tag tone="ok">{tr("web.plugins.is_installed")}</Tag>;
    if (closed) return <Tag>{tr("web.plugins.unavailable")}</Tag>;
    return <button type="button" className="button sbtn" disabled={Boolean(install.busy)}
      aria-label={tr("web.plugins.install_name", { name: plugin.title })}
      onClick={() => { void install.install(origin, plugin); }}>
      {tr(install.busy === plugin.name ? "web.plugins.installing" : "web.plugins.install")}</button>;
  };
  return <li className="plugin-market-item">
    <div className="plugin-market-head">
      <LetterTile name={plugin.title} />
      <div className="plugin-market-who">
        <button type="button" className="plugin-market-name" disabled={closed || Boolean(install.busy)}
          onClick={() => install.look(origin, plugin)}>{plugin.title}</button>
        <span className="hint">{facts(plugin, several ? market.name : "")}</span>
      </div>
      {side()}
    </div>
    <p className="plugin-market-text" title={plugin.description}>{plugin.description}</p>
    <span className="hint">{closed ? why : parts && partsLine(parts, tr)}</span>
  </li>;
}
