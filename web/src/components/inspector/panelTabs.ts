import type { IconName } from "../ui/Icon";
import {
  changeNode, clampSplit, freshId, groupsOf, isSplit, splitGroup, type Group, type LayoutNode, type Side, type Split,
} from "./panelLayout";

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
  /** The groups of tabs and how they share the panel. The overview is in one of them, always first. */
  root: LayoutNode<TabId>;
  /** The group last used: what is opened goes there. */
  focus: string;
  /** What was looked at before, latest first. */
  recent: TabId[];
};

export const NO_TABS: PanelTabs = { root: { id: "g1", tabs: ["task"], active: "task" }, focus: "g1", recent: [] };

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
const groupWith = (tabs: PanelTabs, id: TabId) => groupsOf(tabs.root).find((group) => group.tabs.includes(id));
export const focusedGroup = (tabs: PanelTabs) => {
  const groups = groupsOf(tabs.root);
  return groups.find((group) => group.id === tabs.focus) ?? groups[0];
};

/** All tabs, group by group; the overview, which is always there, is left out. */
export const openTabs = (tabs: PanelTabs) => without(groupsOf(tabs.root).flatMap((group) => group.tabs), "task");
/** What is on view: one tab of each group. */
export const shownTabs = (tabs: PanelTabs) => groupsOf(tabs.root).map((group) => group.active);

const inGroup = (tabs: PanelTabs, id: string, change: (group: Group<TabId>) => Group<TabId> | null): PanelTabs => {
  const root = changeNode(tabs.root, id, (node) => (isSplit(node) ? node : change(node)));
  return root ? { ...tabs, root } : tabs;
};

/** Makes a group the one in use, remembering what was looked at until now. */
export function focusGroup(tabs: PanelTabs, id: string, before = focusedGroup(tabs).active): PanelTabs {
  const next = groupsOf(tabs.root).find((group) => group.id === id);
  if (!next || (tabs.focus === id && next.active === before)) return tabs;
  return { ...tabs, focus: id, recent: [before, ...without(tabs.recent, next.active, before)] };
}

/** Shows a tab where it is, or opens it in the group last used. */
export function showTab(tabs: PanelTabs, id: TabId): PanelTabs {
  const focused = focusedGroup(tabs);
  const group = groupWith(tabs, id) ?? focused;
  if (focused.active === id) return tabs;
  const list = group.tabs.includes(id) ? group.tabs : [...group.tabs, id];
  return focusGroup(inGroup(tabs, group.id, (item) => ({ ...item, tabs: list, active: id })), group.id, focused.active);
}

/** Takes a tab out of its group: the one looked at before it comes back, and an empty group goes. */
function takeOut(tabs: PanelTabs, group: Group<TabId>, id: TabId): PanelTabs {
  const rest = without(group.tabs, id);
  if (!rest.length) return inGroup(tabs, group.id, () => null);
  const neighbour = rest[Math.max(0, group.tabs.indexOf(id) - 1)];
  const active = group.active === id ? tabs.recent.find((item) => rest.includes(item)) ?? neighbour : group.active;
  return inGroup(tabs, group.id, (item) => ({ ...item, tabs: rest, active }));
}

/** Closes a tab; the overview stays. */
export function closeTab(tabs: PanelTabs, id: TabId): PanelTabs {
  const group = groupWith(tabs, id);
  if (id === "task" || !group) return tabs;
  const next = takeOut(tabs, group, id);
  const groups = groupsOf(next.root);
  const recent = without(tabs.recent, id);
  const before = groups.find((item) => item.id === tabs.focus)
    ?? recent.map((tab) => groups.find((item) => item.active === tab)).find(Boolean) ?? groups[0];
  return { ...next, focus: before.id, recent: without(recent, before.active) };
}

/** Where a tab is put: at a place among a group's tabs, or on one side of the group, in a new one. */
export type TabPlace = { group: string; index: number } | { group: string; side: Side };

export function moveTab(tabs: PanelTabs, id: TabId, place: TabPlace): PanelTabs {
  const from = groupWith(tabs, id);
  const target = groupsOf(tabs.root).find((group) => group.id === place.group);
  if (!from || !target) return tabs;
  const before = focusedGroup(tabs).active;
  if ("side" in place) {
    if (from === target && from.tabs.length === 1) return tabs;
    const added: Group<TabId> = { id: freshId(tabs.root, "g"), tabs: [id], active: id };
    const taken = takeOut(tabs, from, id);
    return focusGroup({ ...taken, root: splitGroup(taken.root, target.id, place.side, added) }, added.id, before);
  }
  const was = from === target ? from.tabs.indexOf(id) : -1;
  const rest = without(target.tabs, id);
  // The overview keeps the first place.
  const first = id !== "task" && rest[0] === "task" ? 1 : 0;
  const last = id === "task" ? 0 : rest.length;
  const index = Math.min(last, Math.max(first, place.index - (was >= 0 && was < place.index ? 1 : 0)));
  if (index === was && from.active === id) return focusGroup(tabs, target.id);
  const taken = from === target ? tabs : takeOut(tabs, from, id);
  const list = [...rest.slice(0, index), id, ...rest.slice(index)];
  return focusGroup(inGroup(taken, target.id, (group) => ({ ...group, tabs: list, active: id })), target.id, before);
}

/** Whether a tab let go there would change anything. */
export const canMoveTab = (tabs: PanelTabs, id: TabId, place: TabPlace) => {
  const moved = moveTab(tabs, id, place);
  return JSON.stringify(moved.root) !== JSON.stringify(tabs.root);
};

export function resizeSplit(tabs: PanelTabs, id: string, ratio: number): PanelTabs {
  const root = changeNode(tabs.root, id, (node) => (isSplit(node) ? { ...node, ratio: clampSplit(ratio) } : node));
  return root ? { ...tabs, root } : tabs;
}

/** Gives a tab another id in its place, as when a page tab goes to another address. */
export function replaceTab(tabs: PanelTabs, from: TabId, to: TabId): PanelTabs {
  if (groupWith(tabs, to)) return showTab(closeTab(tabs, from), to);
  const group = groupWith(tabs, from);
  if (!group) return tabs;
  const swap = (id: TabId) => (id === from ? to : id);
  return {
    ...inGroup(tabs, group.id, (item) => ({ ...item, tabs: item.tabs.map(swap), active: swap(item.active) })),
    recent: tabs.recent.map(swap),
  };
}

/** What was looked at, latest first: the tab in use, the others on view, then those before. */
export const lookedAt = (tabs: PanelTabs): TabId[] => [
  focusedGroup(tabs).active, ...shownTabs(tabs), ...tabs.recent, ...openTabs(tabs).reverse(),
];

/** The side conversation that was looked at last, among those with a tab. */
export function currentSide(tabs: PanelTabs): string | null {
  const last = lookedAt(tabs).find((id) => sideIdOf(id) !== null);
  return last ? sideIdOf(last) : null;
}

/** Matches the shell tabs to the shells there are: any window can open or close one. */
export function syncShells(tabs: PanelTabs, shellIds: string[]): PanelTabs {
  const gone = openTabs(tabs).filter((id) => {
    const shell = shellIdOf(id);
    return shell !== null && !shellIds.includes(shell);
  });
  const next = gone.reduce(closeTab, tabs);
  const added = shellIds.map((id): TabId => `shell:${id}`).filter((id) => !openTabs(next).includes(id));
  return added.length
    ? inGroup(next, focusedGroup(next).id, (group) => ({ ...group, tabs: [...group.tabs, ...added] })) : next;
}

const KEY = "wright.inspector.tabs";
const SESSIONS_KEPT = 30;
type Stored = Record<string, unknown>;

function readStored(): Stored {
  try { return (JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}) as Stored; } catch { return {}; }
}

const isList = (value: unknown): value is TabId[] => Array.isArray(value)
  && value.every((item) => typeof item === "string");

function isNode(value: unknown): value is LayoutNode<TabId> {
  const node = value as Partial<Group<TabId> & Split<TabId>> | null;
  if (!node || typeof node.id !== "string") return false;
  if (node.children) {
    return node.children.length === 2 && node.children.every(isNode) && typeof node.ratio === "number"
      && (node.dir === "row" || node.dir === "column");
  }
  return isList(node.tabs) && node.active !== undefined && node.tabs.includes(node.active);
}

/** Tabs saved when the panel had one strip and at most one tab under another. */
type OldTabs = { open: TabId[]; active: TabId; lower?: TabId | null; recent: TabId[] };
const isOld = (value: Partial<OldTabs>): value is OldTabs => isList(value.open) && isList(value.recent)
  && typeof value.active === "string";

function fromOld(saved: OldTabs, sessionId: string): PanelTabs {
  // There used to be one side conversation, whose tab had no id.
  const named = (id: string) => (id === "aside" ? `aside:${sessionId}-side` : id) as TabId;
  const list = ["task" as TabId, ...saved.open.map(named)];
  const active = named(saved.active);
  const tabs: PanelTabs = {
    root: { id: "g1", tabs: list, active: list.includes(active) ? active : "task" }, focus: "g1",
    recent: saved.recent.map(named).filter((id) => list.includes(id)),
  };
  const lower = saved.lower ? named(saved.lower) : null;
  return lower && lower !== active ? focusGroup(moveTab(tabs, lower, { group: "g1", side: "bottom" }), "g1") : tabs;
}

/** The tabs a session was left with, so a reload finds them again. */
export function loadTabs(sessionId: string): PanelTabs {
  const saved = readStored()[sessionId] as Partial<PanelTabs & OldTabs> | undefined;
  if (!saved) return NO_TABS;
  if (isNode(saved.root) && isList(saved.recent) && typeof saved.focus === "string") {
    const { root, focus, recent } = saved;
    return groupsOf(root).filter((group) => group.tabs.includes("task")).length === 1 ? { root, focus, recent } : NO_TABS;
  }
  return isOld(saved) ? fromOld(saved, sessionId) : NO_TABS;
}

export function saveTabs(sessionId: string, tabs: PanelTabs) {
  const kept = Object.entries(readStored()).filter(([id]) => id !== sessionId).slice(-(SESSIONS_KEPT - 1));
  const mine: Array<[string, PanelTabs]> = openTabs(tabs).length ? [[sessionId, tabs]] : [];
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries([...kept, ...mine])));
  } catch { /* storage unavailable */ }
}
