import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { formatTokens } from "../../../numbers";
import type { MarketPlugin, Marketplace } from "../../../types";
import { confirmDialog, promptDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import type { MenuEntry } from "../../ui/Menu";
import { Select } from "../../ui/Select";
import { Tag } from "../capability";
import { relativeTime } from "../memory/labels";
import { categoryLabel } from "./pluginText";
import { messageOf } from "./resources";
import type { PluginInstall } from "./usePluginInstall";

const PAGE = 40;
const ALL = "";
type Listed = { plugin: MarketPlugin; market: Marketplace };

/** The lists of plugins, as they were last downloaded. Old ones are fetched again when they are opened. */
function useMarketplaces(installed: string) {
  const [markets, setMarkets] = useState<Marketplace[] | null>(null);
  const [busy, setBusy] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const asked = useRef(new Set<string>());

  const apply = useCallback(async (key: string, work: () => Promise<{ marketplaces: Marketplace[] }>) => {
    setBusy(key);
    setErrors((now) => ({ ...now, [key]: "" }));
    try {
      setMarkets((await work()).marketplaces);
      return true;
    } catch (reason) {
      setErrors((now) => ({ ...now, [key]: messageOf(reason) }));
      return false;
    } finally {
      setBusy("");
    }
  }, []);
  useEffect(() => {
    let current = true;
    api.marketplaces().then((view) => { if (current) setMarkets(view.marketplaces); },
      (reason) => { if (current) setErrors({ [ALL]: messageOf(reason) }); });
    return () => { current = false; };
  }, [installed]);
  // Each list once per visit: one that cannot be reached is not asked over and over.
  useEffect(() => {
    const next = !busy && markets?.find((market) => market.stale && !asked.current.has(market.name));
    if (!next) return;
    asked.current.add(next.name);
    void apply(next.name, () => api.refreshMarketplace(next.name));
  }, [markets, busy, apply]);
  return { markets, busy, errors: Object.values(errors).filter(Boolean), apply };
}

export function PluginMarket({ install, installed }: { install: PluginInstall; installed: string }) {
  const tr = useT();
  const { markets, busy, errors, apply } = useMarketplaces(installed);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState(ALL);
  const [chosen, setChosen] = useState(ALL);
  const [limit, setLimit] = useState(PAGE);
  const shown = useMemo(() => (markets ?? []).filter((market) => !chosen || market.name === chosen), [markets, chosen]);
  const all = useMemo(() => shown
    .flatMap((market) => market.plugins.map((plugin): Listed => ({ plugin, market })))
    .sort((a, b) => b.plugin.installs - a.plugin.installs || a.plugin.title.localeCompare(b.plugin.title)), [shown]);
  const found = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return all.filter(({ plugin }) => (!category || (plugin.category || "other") === category) && words.every((word) =>
      `${plugin.name} ${plugin.title} ${plugin.description} ${plugin.author} ${plugin.category}`.toLowerCase().includes(word)));
  }, [all, query, category]);
  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const { plugin } of all) counts.set(plugin.category || "other", (counts.get(plugin.category || "other") ?? 0) + 1);
    // Whatever has no kind of its own comes last.
    return [...counts].sort(([a, first], [b, second]) => Number(a === "other") - Number(b === "other") || second - first);
  }, [all]);
  const filter = (change: () => void) => { change(); setLimit(PAGE); };

  const add = async () => {
    const source = await promptDialog({
      title: tr("web.plugins.market.add"), message: tr("web.plugins.market.add_hint"),
      placeholder: tr("web.plugins.source_placeholder"), confirmLabel: tr("web.plugins.market.add_action"),
    });
    if (source) await apply(ALL, () => api.addMarketplace(source.trim()));
  };
  const remove = async (market: Marketplace) => {
    const title = tr("web.plugins.remove_confirm", { name: market.name });
    if (!await confirmDialog({ title, message: tr("web.plugins.market.remove_hint"), danger: true })) return;
    if (await apply(market.name, () => api.removeMarketplace(market.name))) setChosen(ALL);
  };
  const refresh = async () => {
    for (const market of shown) if (!market.folder) await apply(market.name, () => api.refreshMarketplace(market.name));
  };
  const actions: MenuEntry[] = [
    "separator",
    { label: tr("web.plugins.market.refresh"), icon: <Icon name="retry" size={14} />, disabled: Boolean(busy),
      onSelect: () => { void refresh(); } },
    { label: tr("web.plugins.market.add"), icon: <Icon name="plus" size={14} />, onSelect: () => { void add(); } },
    ...shown.length === 1 ? [{
      label: tr("web.plugins.market.remove", { name: shown[0].name }), icon: <Icon name="trash" size={14} />, danger: true,
      onSelect: () => { void remove(shown[0]); },
    }] : [],
  ];
  const state = () => {
    if (busy) return tr("web.plugins.market.refreshing");
    const updated = shown.map((market) => market.updated ?? 0).filter(Boolean);
    const count = tr("web.plugins.market.count", { count: found.length });
    if (!updated.length) return count;
    const time = relativeTime(tr, new Date(Math.min(...updated) * 1000).toISOString());
    return `${count} · ${tr("web.plugins.market.updated", { time })}`;
  };

  return <div className="plugin-market">
    <div className="plugin-market-bar">
      <label className="plugin-market-search"><Icon name="search" size={14} />
        <input type="search" value={query} placeholder={tr("web.plugins.market.search")} aria-label={tr("web.plugins.market.search")}
          onChange={(event) => filter(() => setQuery(event.target.value))} />
      </label>
      <Select className="field-select" ariaLabel={tr("web.plugins.market.category")} value={category}
        onChange={(value) => filter(() => setCategory(value))}
        options={[{ value: ALL, label: tr("web.plugins.market.all_categories") }, ...categories.map(([value, count]) => (
          { value, label: categoryLabel(value, tr), hint: String(count) }))]} />
      <Select className="field-select" ariaLabel={tr("web.plugins.market.which")} value={chosen} align="end"
        onChange={(value) => filter(() => setChosen(value))}
        options={[{ value: ALL, label: tr("web.plugins.market.all") },
          ...(markets ?? []).map((market) => ({ value: market.name, label: market.name, hint: market.source }))]}
        actions={actions} />
    </div>
    <p className="hint plugin-market-state" role="status">{markets && state()}</p>
    {[...errors, ...shown.map((market) => market.problem).filter(Boolean)].map((error) => (
      <p key={error} className="settings-problem" role="alert">{error}</p>))}
    <ul className="plugin-market-list">
      {found.slice(0, limit).map((item) => <MarketItem key={`${item.market.name}/${item.plugin.name}`} item={item} install={install} />)}
    </ul>
    {found.length > limit && <button type="button" className="button plugin-market-more" onClick={() => setLimit(limit + PAGE)}>
      {tr("web.plugins.market.more", { count: Math.min(PAGE, found.length - limit) })}</button>}
    {markets && !found.length && !busy && <p className="rule-empty">{tr("web.plugins.market.none")}</p>}
  </div>;
}

function MarketItem({ item: { plugin, market }, install }: { item: Listed; install: PluginInstall }) {
  const tr = useT();
  const origin = { source: market.source, name: plugin.name };
  const busy = install.busy === plugin.name;
  const facts = [
    plugin.author, categoryLabel(plugin.category, tr),
    plugin.installs > 0 && tr("web.plugins.installs", { count: formatTokens(plugin.installs) }),
  ].filter(Boolean).join(" · ");
  const side = () => {
    if (plugin.installed) return <Tag tone="ok">{tr("web.plugins.is_installed")}</Tag>;
    if (plugin.unavailable) return <Tag>{tr("web.plugins.unavailable")}</Tag>;
    return <button type="button" className="button sbtn" disabled={Boolean(install.busy)}
      aria-label={tr("web.plugins.install_name", { name: plugin.title })}
      onClick={() => { void install.install(origin, plugin); }}>{tr(busy ? "web.plugins.installing" : "web.plugins.install")}</button>;
  };
  return <li className="plugin-market-item">
    <div className="plugin-market-head">
      <button type="button" className="plugin-market-name" disabled={Boolean(plugin.unavailable || install.busy)}
        onClick={() => install.look(origin, plugin)}>{plugin.title}</button>
      {side()}
    </div>
    <p className="plugin-market-text" title={plugin.description}>{plugin.description}</p>
    <span className="hint">{plugin.unavailable ? tr("web.plugins.unavailable_hint", { kind: plugin.unavailable }) : facts}</span>
  </li>;
}
