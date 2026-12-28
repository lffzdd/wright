import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../../api";
import type { MarketPlugin, Marketplace, PluginParts } from "../../../types";
import { messageOf } from "./resources";

export type Listed = { plugin: MarketPlugin; market: Marketplace };

const LOOK_AT_ONCE = 4;
const keyOf = ({ market, plugin }: Listed) => `${market.name}/${plugin.name}`;

/** The lists of plugins, as they were last downloaded. Old ones are fetched again when they are opened. */
export function useMarketplaces(installed: string) {
  const [markets, setMarkets] = useState<Marketplace[] | null>(null);
  const [busy, setBusy] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const asked = useRef(new Set<string>());

  const apply = useCallback(async (key: string, work: () => Promise<{ marketplaces: Marketplace[] }>) => {
    setBusy(key);
    setErrors((now) => ({ ...now, [key]: "" }));
    try {
      setMarkets((await work()).marketplaces);
    } catch (reason) {
      setErrors((now) => ({ ...now, [key]: messageOf(reason) }));
    } finally {
      setBusy("");
    }
  }, []);
  useEffect(() => {
    let current = true;
    api.marketplaces().then((view) => { if (current) setMarkets(view.marketplaces); },
      (reason) => { if (current) setErrors({ list: messageOf(reason) }); });
    return () => { current = false; };
  }, [installed]);
  // Each list once per visit: one that cannot be reached is not asked over and over.
  useEffect(() => {
    const next = !busy && markets?.find((market) => market.stale && !asked.current.has(market.name));
    if (!next) return;
    asked.current.add(next.name);
    void apply(next.name, () => api.refreshMarketplace(next.name));
  }, [markets, busy, apply]);
  const all = useMemo(() => (markets ?? [])
    .flatMap((market) => market.plugins.map((plugin): Listed => ({ plugin, market })))
    .sort((a, b) => b.plugin.installs - a.plugin.installs || a.plugin.title.localeCompare(b.plugin.title)), [markets]);

  return {
    markets, all, busy, errors: Object.values(errors).filter(Boolean),
    add: (source: string) => apply(source, () => api.addMarketplace(source)),
    remove: (name: string) => apply(name, () => api.removeMarketplace(name)),
    refresh: async () => {
      for (const { folder, name } of markets ?? []) if (!folder) await apply(name, () => api.refreshMarketplace(name));
    },
  };
}

export type Marketplaces = ReturnType<typeof useMarketplaces>;

/** What is in the plugins. For those that are kept elsewhere it is looked up while they are on the screen. */
export function usePluginParts() {
  const [found, setFound] = useState<Record<string, PluginParts | null>>({});
  const [visible, setVisible] = useState<Listed[]>([]);
  const [turn, setTurn] = useState(0);
  const asked = useRef(new Set<string>());
  const running = useRef(false);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    if (running.current) return;
    const unknown = visible.filter((item) => (
      !item.plugin.parts && !item.plugin.unavailable && !asked.current.has(keyOf(item))));
    const market = unknown[0]?.market.name;
    if (!market) return;
    const batch = unknown.filter((item) => item.market.name === market).slice(0, LOOK_AT_ONCE);
    batch.forEach((item) => asked.current.add(keyOf(item)));
    running.current = true;
    const settle = (parts: Record<string, PluginParts | null>) => {
      running.current = false;
      if (!mounted.current) return;
      const named = batch.map((item) => [keyOf(item), parts[item.plugin.name] ?? null]);
      setFound((now) => ({ ...now, ...Object.fromEntries(named) }));
      setTurn((now) => now + 1);
    };
    // Not knowing what is in a plugin only leaves a line out.
    api.pluginParts(market, batch.map((item) => item.plugin.name)).then((view) => settle(view.parts), () => settle({}));
  }, [visible, turn]);
  const partsIn = useCallback((item: Listed) => item.plugin.parts ?? found[keyOf(item)] ?? null, [found]);
  const waiting = useCallback((item: Listed) => (
    !item.plugin.parts && !item.plugin.unavailable && !(keyOf(item) in found)), [found]);
  return { partsIn, waiting, look: setVisible };
}
