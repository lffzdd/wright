import { useEffect, useMemo, useState } from "react";
import { Fire } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import type { PluginRow, SecretPlace } from "../../../types";
import { SearchBox } from "../../ui/SearchBox";
import { aboutPlugin, chartsOf } from "./knownMarkets";
import { RowTip } from "./fields";
import { MarketPicker } from "./MarketPicker";
import { MarketCard } from "./MarketCard";
import { McpAddDrawer } from "./McpAddDrawer";
import type { SavedServer } from "./McpForm";
import type { McpListing } from "./mcpListing";
import { McpListings } from "./McpListings";
import type { McpConfigState } from "./resources";
import { counted, PART_KINDS, type PartKind } from "./pluginText";
import { useMarketplaces, usePluginParts, type Listed } from "./useMarketplaces";
import type { PluginInstall } from "./usePluginInstall";

const PAGE = 40;
/** The first page, every plugin, or those that bring one kind of thing. */
type View = "home" | "all" | PartKind;

/** What adding a server takes, and what follows. */
export type McpHost = { mcp: McpConfigState; keysGoTo?: SecretPlace; onAdded: (server: SavedServer) => void };

/** Everything that can be added, plugins and MCP servers alike. */
export function PluginMarket({ install, plugins, servers }: {
  install: PluginInstall; plugins: PluginRow[]; servers: McpHost;
}) {
  const tr = useT();
  const installed = plugins.map((plugin) => plugin.name).join(" ");
  const [adding, setAdding] = useState<McpListing | null>(null);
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
  const charts = useMemo(() => chartsOf(all), [all]);
  // Other lists say nothing about what is good or popular.
  const home = view === "home" && !query.trim() && charts.length > 0;
  const shown = useMemo(() => (home ? charts.flatMap(({ items }) => items) : matching.slice(0, limit)),
    [home, charts, matching, limit]);
  useEffect(() => look(shown), [look, shown]);

  const cards = (items: Listed[]) => <ul className="listing-grid">
    {items.map((item) => <MarketCard key={`${item.market.name}/${item.plugin.name}`} item={item} parts={partsIn(item)} waiting={waiting(item)}
      several={(markets?.length ?? 0) > 1} install={install} />)}
  </ul>;
  const listings = (onAll?: () => void) => <McpListings query={query}
    servers={servers.mcp.data?.servers ?? []} plugins={plugins} onAdd={setAdding} onAll={onAll} />;
  // A search looks among both; a kind of thing that plugins bring is only in those.
  const withServers = !home && (kind === "mcp_servers" || !kind);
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
      {charts.map(({ id, items }, index) => <section key={id}>
        <div className="plugin-market-title"><h3>
          {id === "popular" && <Fire className="popular-mark" size={16} weight="fill" aria-hidden="true" />}
          {tr(`web.plugins.chart.${id}`)}<RowTip text={tr(`web.plugins.chart.${id}.hint`)} /></h3>
          {index === 0 && <button type="button" className="text-button" onClick={() => show("all")}>
            {tr("web.plugins.show_all", { count: all.length })}</button>}</div>
        {cards(items)}
      </section>)}
      {listings(() => show("mcp_servers"))}
    </>}
    {kind === "mcp_servers" && listings()}
    {!home && markets && <section>
      {withServers && <div className="plugin-market-title"><h3>
        {tr(kind ? "web.plugins.with_servers" : "web.settings.page.plugins")}</h3></div>}
      {matching.length > 0 && <p className="hint plugin-market-state" role="status">
        {counted(tr, "web.plugins.market.count", matching.length)}</p>}
      {cards(shown)}
      {matching.length > limit && <button type="button" className="button plugin-market-more" onClick={() => setLimit(limit + PAGE)}>
        {tr("web.plugins.market.more", { count: Math.min(PAGE, matching.length - limit) })}</button>}
      {!matching.length && !busy && <p className="rule-empty">
        {tr(markets.length ? "web.plugins.market.none" : "web.plugins.market.no_lists")}</p>}
      {unknown > 0 && <p className="hint plugin-market-unknown">{counted(tr, "web.plugins.market.unknown", unknown)}</p>}
    </section>}
    {withServers && !kind && listings()}
    {adding && <McpAddDrawer listing={adding} mcp={servers.mcp} keysGoTo={servers.keysGoTo}
      onClose={() => setAdding(null)} onAdded={(name) => { setAdding(null); servers.onAdded({ scope: "user", name }); }} />}
  </div>;
}
