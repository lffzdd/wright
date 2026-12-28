import { useEffect, useMemo, useState } from "react";
import { useT } from "../../../i18n";
import { SearchBox } from "../../ui/SearchBox";
import { aboutPlugin, FEATURED } from "./knownMarkets";
import { MarketPicker } from "./MarketPicker";
import { MarketCard } from "./MarketCard";
import { counted, PART_KINDS, type PartKind } from "./pluginText";
import { useMarketplaces, usePluginParts, type Listed } from "./useMarketplaces";
import type { PluginInstall } from "./usePluginInstall";

const PAGE = 40;
const POPULAR = 12;
/** The first page, every plugin, or those that bring one kind of thing. */
type View = "home" | "all" | PartKind;

export function PluginMarket({ install, installed }: { install: PluginInstall; installed: string }) {
  const tr = useT();
  const lists = useMarketplaces(installed);
  const { partsIn, waiting, look } = usePluginParts();
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>("home");
  const [limit, setLimit] = useState(PAGE);
  const { all, markets, busy } = lists;
  const found = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return all.filter(({ plugin, market }) => words.every((word) =>
      [plugin.name, plugin.title, plugin.description, aboutPlugin(plugin, market.name, tr), plugin.author,
        plugin.category].join(" ").toLowerCase().includes(word)));
  }, [all, query, tr]);
  const kind = view === "home" || view === "all" ? null : view;
  const matching = useMemo(() => (
    kind ? found.filter((item) => partsIn(item)?.[kind]) : found), [found, kind, partsIn]);
  const unknown = kind ? found.filter((item) => !partsIn(item) && !item.plugin.unavailable).length : 0;
  const featured = useMemo(() => FEATURED.names.flatMap((name) =>
    all.filter((item) => item.market.name === FEATURED.market && item.plugin.name === name)), [all]);
  const popular = useMemo(() =>
    all.filter((item) => item.plugin.installs > 0 && !featured.includes(item)).slice(0, POPULAR), [all, featured]);
  // Without the official list nothing is known about what is good or popular.
  const home = view === "home" && !query.trim() && featured.length + popular.length > 0;
  const shown = useMemo(() => (home ? [...featured, ...popular] : matching.slice(0, limit)),
    [home, featured, popular, matching, limit]);
  useEffect(() => look(shown), [look, shown]);

  const cards = (items: Listed[]) => <ul className="listing-grid">
    {items.map((item) => <MarketCard key={`${item.market.name}/${item.plugin.name}`} item={item} parts={partsIn(item)} waiting={waiting(item)}
      several={(markets?.length ?? 0) > 1} install={install} />)}
  </ul>;
  const show = (next: View) => { setView(next); setLimit(PAGE); };
  const problems = [...lists.errors, ...(markets ?? []).map((market) => market.problem).filter(Boolean)];
  return <div className="plugin-market">
    <div className="plugin-market-bar">
      <SearchBox label={tr("web.plugins.market.search")} value={query} onChange={(value) => { setQuery(value); setLimit(PAGE); }} />
      <MarketPicker lists={lists} />
    </div>
    <div className="filter-chips" role="radiogroup" aria-label={tr("web.plugins.kinds")}>
      {(["home", ...PART_KINDS] as const).map((value) => <button key={value} type="button" role="radio"
        aria-checked={view === value || (value === "home" && view === "all")} onClick={() => show(value)}>
        {tr(`web.plugins.kind.${value}`)}</button>)}
    </div>
    {problems.map((error) => <p key={error} className="settings-problem" role="alert">{error}</p>)}
    {busy && <p className="hint" role="status">{tr("web.plugins.market.refreshing")}</p>}
    {home && <>
      {featured.length > 0 && <section>
        <div className="plugin-market-title"><h3>{tr("web.plugins.featured")}</h3></div>
        {cards(featured)}
      </section>}
      <section>
        <div className="plugin-market-title"><h3>{tr("web.plugins.popular")}</h3>
          <button type="button" className="text-button" onClick={() => show("all")}>
            {tr("web.plugins.show_all", { count: all.length })}</button></div>
        {cards(popular)}
      </section>
    </>}
    {!home && markets && <section>
      {matching.length > 0 && <p className="hint plugin-market-state" role="status">
        {counted(tr, "web.plugins.market.count", matching.length)}</p>}
      {cards(shown)}
      {matching.length > limit && <button type="button" className="button plugin-market-more" onClick={() => setLimit(limit + PAGE)}>
        {tr("web.plugins.market.more", { count: Math.min(PAGE, matching.length - limit) })}</button>}
      {!matching.length && !busy && <p className="rule-empty">
        {tr(markets.length ? "web.plugins.market.none" : "web.plugins.market.no_lists")}</p>}
      {unknown > 0 && <p className="hint plugin-market-unknown">{counted(tr, "web.plugins.market.unknown", unknown)}</p>}
    </section>}
  </div>;
}
