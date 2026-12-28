import { getLocale, useT } from "../../../i18n";
import type { MarketPlugin, PluginParts } from "../../../types";
import { Tag } from "../capability";
import { aboutPlugin, marketTitle } from "./knownMarkets";
import { ListingCard, PartTags } from "./ListingCard";
import type { Listed } from "./useMarketplaces";
import type { PluginInstall } from "./usePluginInstall";

/** Who made it and how often it was installed, as far as the list says. */
export function useListingFacts() {
  const tr = useT();
  const count = new Intl.NumberFormat(getLocale(), { notation: "compact", maximumSignificantDigits: 3 });
  return (plugin: MarketPlugin, market = "") => [
    plugin.author, market && marketTitle(market, tr),
    plugin.installs > 0 && tr("web.plugins.installs", { count: count.format(plugin.installs) }),
  ].filter(Boolean).join(" · ");
}

export function MarketCard({ item, parts, waiting, several, install }: {
  item: Listed; parts: PluginParts | null; waiting: boolean; several: boolean; install: PluginInstall;
}) {
  const tr = useT();
  const facts = useListingFacts();
  const { plugin, market } = item;
  const origin = { source: market.source, name: plugin.name };
  // It was read, and Wright can use nothing of it.
  const empty = parts !== null && !Object.keys(parts).length;
  const closed = Boolean(plugin.unavailable) || empty;
  const why = plugin.unavailable ? tr("web.plugins.unavailable_hint", { kind: plugin.unavailable })
    : tr("web.plugins.nothing_usable");
  const side = () => {
    if (plugin.installed) return <Tag tone="ok">{tr("web.plugins.is_installed")}</Tag>;
    if (closed) return <Tag>{tr("web.plugins.unavailable")}</Tag>;
    return <button type="button" className="button sbtn" disabled={Boolean(install.busy)}
      aria-label={tr("web.plugins.install_name", { name: plugin.title })}
      onClick={() => { void install.install(origin, plugin); }}>
      {tr(install.busy === plugin.name ? "web.plugins.installing" : "web.plugins.install")}</button>;
  };
  const about = aboutPlugin(plugin, market.name, tr);
  const tags = () => {
    if (closed) return <span className="hint">{why}</span>;
    if (parts) return <PartTags parts={parts} />;
    return waiting && <span className="listing-tag waiting" aria-hidden="true" />;
  };
  const open = () => { void install.look(origin, { ...plugin, description: about }, market.name, parts); };
  return <ListingCard name={plugin.title} by={facts(plugin, several ? market.name : "")} text={about}
    onOpen={closed || install.busy ? undefined : open}
    tags={tags()} side={side()} />;
}
