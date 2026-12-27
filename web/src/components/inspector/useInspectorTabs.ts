import { useCallback, useLayoutEffect, useState } from "react";
import {
  closeTab, isTerminalTab, loadTabs, replaceTab, saveTabs, showTab, splitTabs, syncShells, type TabId,
} from "./panelTabs";

/** The panel's tabs for one session. `onTab` tells the window what is shown: the changes take more room. */
export function useInspectorTabs(
  sessionId: string, onTab?: (tab: TabId, lower: TabId | null, owner?: string) => void,
) {
  const [tabs, setTabs] = useState(() => loadTabs(sessionId));
  // What a reload brings back must not take the cursor from the message box; what the person opens may.
  const [touched, setTouched] = useState(false);
  const show = useCallback((id: TabId) => { setTouched(true); setTabs((current) => showTab(current, id)); }, []);
  const close = useCallback((id: TabId) => { setTouched(true); setTabs((current) => closeTab(current, id)); }, []);
  const split = useCallback((id: TabId | null) => {
    setTouched(true);
    setTabs((current) => splitTabs(current, id));
  }, []);
  const replace = useCallback((from: TabId, to: TabId) => {
    setTouched(true);
    setTabs((current) => replaceTab(current, from, to));
  }, []);
  /** Leaves the terminal for what was shown before it. */
  const leaveTerminal = useCallback(() => {
    setTabs((current) => showTab(current, current.recent.find((id) => !isTerminalTab(id)) ?? "task"));
  }, []);
  /** Null keeps the terminal out of the panel, and its tabs with it. */
  const setShells = useCallback((ids: string[] | null) => {
    setTabs((current) => (ids ? syncShells(current, ids) : closeTab(syncShells(current, []), "agent")));
  }, []);
  useLayoutEffect(() => { onTab?.(tabs.active, tabs.lower, sessionId); }, [tabs.active, tabs.lower, sessionId, onTab]);
  useLayoutEffect(() => { saveTabs(sessionId, tabs); }, [sessionId, tabs]);
  return { ...tabs, touched, show, close, split, replace, leaveTerminal, setShells };
}

export type InspectorTabsState = ReturnType<typeof useInspectorTabs>;
