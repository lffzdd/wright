import { useCallback, useLayoutEffect, useMemo, useState } from "react";
import { isSplit } from "./panelLayout";
import {
  closeTab, focusedGroup, focusGroup, isTerminalTab, loadTabs, lookedAt, moveTab, openTabs, replaceTab, resizeSplit,
  saveTabs, shownTabs, showTab, syncShells, type PanelTabs, type TabId, type TabPlace,
} from "./panelTabs";

/** What the window is told is on view. */
export type ShownTabs = {
  tab: TabId;
  /** Those of the other groups. */
  beside: TabId[];
  /** Whether two groups sit side by side, which takes more room. */
  columns: boolean;
  owner?: string;
};

function hasColumns(node: PanelTabs["root"]): boolean {
  return isSplit(node) && (node.dir === "row" || node.children.some(hasColumns));
}

/** The panel's tabs for one session. `onTab` tells the window what is shown: the changes take more room. */
export function useInspectorTabs(sessionId: string, onTab?: (shown: ShownTabs) => void) {
  const [tabs, setTabs] = useState(() => loadTabs(sessionId));
  // What a reload brings back must not take the cursor from the message box; what the person opens may.
  const [touched, setTouched] = useState(false);
  const change = useCallback((next: (current: PanelTabs) => PanelTabs) => { setTouched(true); setTabs(next); }, []);
  const show = useCallback((id: TabId) => change((current) => showTab(current, id)), [change]);
  const close = useCallback((id: TabId) => change((current) => closeTab(current, id)), [change]);
  const move = useCallback((id: TabId, place: TabPlace) => change((current) => moveTab(current, id, place)), [change]);
  const replace = useCallback((from: TabId, to: TabId) => change((current) => replaceTab(current, from, to)), [change]);
  const resize = useCallback((split: string, ratio: number) => setTabs((now) => resizeSplit(now, split, ratio)), []);
  const focus = useCallback((group: string) => setTabs((current) => focusGroup(current, group)), []);
  /** Leaves the terminal for what was shown before it. */
  const leaveTerminal = useCallback(() => {
    setTabs((current) => showTab(current, current.recent.find((id) => !isTerminalTab(id)) ?? "task"));
  }, []);
  /** Null keeps the terminal out of the panel, and its tabs with it. */
  const setShells = useCallback((ids: string[] | null) => {
    setTabs((current) => (ids ? syncShells(current, ids) : closeTab(syncShells(current, []), "agent")));
  }, []);
  const view = useMemo(() => {
    const { active } = focusedGroup(tabs);
    return {
      active, open: openTabs(tabs), shown: shownTabs(tabs), lookedAt: lookedAt(tabs), columns: hasColumns(tabs.root),
    };
  }, [tabs]);
  useLayoutEffect(() => {
    onTab?.({ tab: view.active, beside: view.shown.filter((id) => id !== view.active), columns: view.columns,
      owner: sessionId });
  }, [view, sessionId, onTab]);
  useLayoutEffect(() => { saveTabs(sessionId, tabs); }, [sessionId, tabs]);
  return { ...view, layout: tabs, touched, show, close, move, replace, resize, focus, leaveTerminal, setShells };
}

export type InspectorTabsState = ReturnType<typeof useInspectorTabs>;
