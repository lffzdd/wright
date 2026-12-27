import type { IconName } from "../ui/Icon";

/** "task" is the overview: always first, never closed. "agent" lists the commands the agent ran. */
export type InspectorTab = "task" | "files" | "changes" | "permissions" | "context" | "agent";
/**
 * Besides those there is a tab for each file kept open, each of the person's shells, each page being looked at
 * and each side conversation.
 */
export type TabId = InspectorTab | `file:${string}` | `shell:${string}` | `page:${string}` | `aside:${string}`;

export const TAB_ICONS: Record<InspectorTab, IconName> = {
  task: "list",
  changes: "diff",
  files: "folder",
  context: "gauge",
  permissions: "shield",
  agent: "zap",
};

export type PanelTabs = {
  /** In the order they were opened; the overview is not listed. */
  open: TabId[];
  active: TabId;
  /** Shown under the active one. */
  lower: TabId | null;
  /** What was active before, latest first. */
  recent: TabId[];
};

export const NO_TABS: PanelTabs = { open: [], active: "task", lower: null, recent: [] };

const valueOf = (id: TabId, prefix: string) => (id.startsWith(prefix) ? id.slice(prefix.length) : null);
export const filePathOf = (id: TabId) => valueOf(id, "file:");
export const shellIdOf = (id: TabId) => valueOf(id, "shell:");
/** Empty for a page tab whose address is still to be typed. */
export const pageUrlOf = (id: TabId) => valueOf(id, "page:");
/** The session id of a side conversation. */
export const sideIdOf = (id: TabId) => valueOf(id, "aside:");
export const isTerminalTab = (id: TabId) => id === "agent" || shellIdOf(id) !== null;

/** The panel's element id; paths may hold characters an id list cannot. */
export const panelDomId = (id: TabId) => `inspector-panel-${encodeURIComponent(id)}`;

const without = (list: TabId[], ...ids: TabId[]) => list.filter((item) => !ids.includes(item));
const opened = (open: TabId[], id: TabId) => (id === "task" || open.includes(id) ? open : [...open, id]);

/** Shows a tab, opening it first if need be. Asking for the lower one swaps the two. */
export function showTab(tabs: PanelTabs, id: TabId): PanelTabs {
  if (id === tabs.active) return tabs;
  return {
    open: opened(tabs.open, id), active: id, lower: id === tabs.lower ? tabs.active : tabs.lower,
    recent: [tabs.active, ...without(tabs.recent, id, tabs.active)],
  };
}

/** Closes a tab; what was looked at before it comes back. */
export function closeTab(tabs: PanelTabs, id: TabId): PanelTabs {
  if (id === "task") return tabs;
  const rest = { ...tabs, open: without(tabs.open, id), recent: without(tabs.recent, id) };
  if (id === tabs.lower) return { ...rest, lower: null };
  if (id !== tabs.active) return rest;
  const active = rest.recent.find((item) => item !== tabs.lower) ?? "task";
  return { ...rest, active, lower: active === tabs.lower ? null : tabs.lower, recent: without(rest.recent, active) };
}

/** Puts a tab under the active one, or with null ends the split. */
export function splitTabs(tabs: PanelTabs, id: TabId | null): PanelTabs {
  if (id !== tabs.active) return { ...tabs, open: id ? opened(tabs.open, id) : tabs.open, lower: id };
  const fallback = id === "task" ? tabs.open.find((item) => item !== id) ?? "task" : "task";
  const active = tabs.recent.find((item) => item !== id) ?? fallback;
  return active === id ? tabs : { ...tabs, active, lower: id, recent: without(tabs.recent, active) };
}

/** Gives a tab another id in its place, as when a page tab goes to another address. */
export function replaceTab(tabs: PanelTabs, from: TabId, to: TabId): PanelTabs {
  if (tabs.open.includes(to)) {
    // Navigating the active tab to what is already open in the lower half merges the split cleanly.
    if (from === tabs.active && to === tabs.lower) {
      return { open: without(tabs.open, from), active: to, lower: null, recent: without(tabs.recent, from, to) };
    }
    return showTab(closeTab(tabs, from), to);
  }
  const swap = (id: TabId) => (id === from ? to : id);
  return {
    open: tabs.open.map(swap), active: swap(tabs.active), lower: tabs.lower && swap(tabs.lower),
    recent: tabs.recent.map(swap),
  };
}

/** The side conversation that was looked at last, among those with a tab. */
export function currentSide({ open, active, lower, recent }: PanelTabs): string | null {
  const last = [active, ...(lower ? [lower] : []), ...recent, ...[...open].reverse()]
    .find((id) => sideIdOf(id) !== null);
  return last ? sideIdOf(last) : null;
}

/** Matches the shell tabs to the shells there are: any window can open or close one. */
export function syncShells(tabs: PanelTabs, shellIds: string[]): PanelTabs {
  const gone = tabs.open.filter((id) => {
    const shell = shellIdOf(id);
    return shell !== null && !shellIds.includes(shell);
  });
  const next = gone.reduce(closeTab, tabs);
  const added = shellIds.map((id): TabId => `shell:${id}`).filter((id) => !next.open.includes(id));
  return added.length ? { ...next, open: [...next.open, ...added] } : next;
}

const KEY = "wright.inspector.tabs";
const SESSIONS_KEPT = 30;
type Stored = Record<string, PanelTabs>;

function readStored(): Stored {
  try { return (JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}) as Stored; } catch { return {}; }
}

const isTabs = (value: PanelTabs | undefined): value is PanelTabs => Boolean(value)
  && Array.isArray(value?.open) && Array.isArray(value?.recent) && typeof value?.active === "string";

/** The tabs a session was left with, so a reload finds them again. */
export function loadTabs(sessionId: string): PanelTabs {
  const saved = readStored()[sessionId];
  if (!isTabs(saved)) return NO_TABS;
  // There used to be one side conversation, whose tab had no id.
  const named = (id: string) => (id === "aside" ? `aside:${sessionId}-side` : id) as TabId;
  return {
    open: saved.open.map(named), active: named(saved.active), lower: saved.lower && named(saved.lower),
    recent: saved.recent.map(named),
  };
}

export function saveTabs(sessionId: string, tabs: PanelTabs) {
  const kept = Object.entries(readStored()).filter(([id]) => id !== sessionId).slice(-(SESSIONS_KEPT - 1));
  const mine: Array<[string, PanelTabs]> = tabs.open.length || tabs.lower ? [[sessionId, tabs]] : [];
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries([...kept, ...mine])));
  } catch { /* storage unavailable */ }
}
