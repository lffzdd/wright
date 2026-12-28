import { useRef, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import type { MarketPlugin, PluginOutcome, PluginParts, PluginRow } from "../../../types";
import { messageOf } from "./resources";

/** Where a plugin comes from: a source, and its name when the source lists several. */
export type PluginOrigin = { source: string; name: string };

/** The window about one plugin: looked at from a list, or asking before it is installed or updated. */
export type PluginWindow = {
  origin: PluginOrigin;
  /** What the list says; shown while the plugin itself is fetched. */
  listing?: MarketPlugin;
  market?: string;
  /** How much of each kind it has; known before the plugin itself. */
  parts?: PluginParts | null;
  plugin?: PluginRow;
  /** The programs to agree to. */
  programs: string[];
  update: boolean;
  /** Why it could not be looked at. */
  failed?: string;
  /** It is installed already, and only looked at. */
  installed?: boolean;
};

/** Installs, updates and looks at plugins, one at a time. */
export function usePluginInstall(onChanged: () => void) {
  const tr = useT();
  const [shown, setShown] = useState<PluginWindow | null>(null);
  /** The name of the plugin that is being fetched, or its source. */
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  /** Those that were opened, to show again at once. */
  const seen = useRef(new Map<string, PluginRow>());

  const attempt = async (key: string, work: () => Promise<boolean>) => {
    if (busy) return false;
    setBusy(key);
    setError("");
    setNotice("");
    try {
      return await work();
    } catch (reason) {
      setError(messageOf(reason));
      return false;
    } finally {
      setBusy("");
    }
  };
  const settle = (outcome: Exclude<PluginOutcome, { status: "choose" }>, next: PluginWindow) => {
    if (outcome.status === "confirm") {
      setShown({ ...next, plugin: outcome.plugin, programs: outcome.programs });
      return false;
    }
    setShown(null);
    const name = outcome.status === "current" ? next.origin.name : outcome.plugin.name;
    setNotice(tr(`web.plugins.${outcome.status}`, { name }));
    onChanged();
    return true;
  };

  return {
    shown, busy, notice, error,
    /** True when it is installed; `choose` gets the names when the source lists several. */
    install: (origin: PluginOrigin, listing?: MarketPlugin, choose?: (names: string[]) => void) =>
      attempt(origin.name || origin.source, async () => {
        const outcome = await api.installPlugin({ ...origin, agreed: [] });
        if (outcome.status === "choose") { choose?.(outcome.names); return false; }
        return settle(outcome, { origin, listing, programs: [], update: false });
      }),
    update: (plugin: PluginRow) => attempt(plugin.name, async () => settle(
      await api.updatePlugin(plugin.name, []) as Exclude<PluginOutcome, { status: "choose" }>,
      { origin: { source: plugin.source, name: plugin.name }, programs: [], update: true },
    )),
    /** Shows a plugin of a list. It does not count as busy, so another can be opened meanwhile. */
    look: async (origin: PluginOrigin, listing: MarketPlugin, market: string, parts: PluginParts | null) => {
      const key = `${origin.source} ${origin.name}`;
      const opened: PluginWindow = { origin, listing, market, parts, programs: [], update: false };
      const fill = (now: PluginWindow | null, plugin?: PluginRow) => (
        now?.origin === origin && plugin ? { ...now, plugin, programs: plugin.programs } : now);
      setError("");
      setShown(fill(opened, seen.current.get(key)));
      try {
        const { plugin } = await api.previewPlugin(origin);
        seen.current.set(key, plugin);
        setShown((now) => fill(now, plugin));
      } catch (reason) {
        setShown((now) => (now?.origin === origin && !now.plugin ? { ...now, failed: messageOf(reason) } : now));
      }
    },
    open: (plugin: PluginRow) => setShown({
      origin: { source: plugin.source, name: plugin.name }, plugin, programs: [], update: false, installed: true,
    }),
    /** Goes on with what the window shows. */
    confirm: (current: PluginWindow) => attempt(current.origin.name || current.origin.source, async () => {
      const { origin, programs, update } = current;
      const outcome = update ? await api.updatePlugin(origin.name, programs)
        : await api.installPlugin({ ...origin, agreed: programs, seen: true });
      return outcome.status !== "choose" && settle(outcome, current);
    }),
    close: () => { setShown(null); setError(""); },
    say: (text: string) => { setNotice(text); setError(""); },
  };
}

export type PluginInstall = ReturnType<typeof usePluginInstall>;
