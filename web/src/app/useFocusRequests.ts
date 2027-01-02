import { useCallback, useState } from "react";
import { useLocalPageLinks } from "../components/inspector/localPage";
import type { InspectorTab, TabId } from "../components/inspector/panelTabs";

export type CallFocus = {
  sessionId: string; callId?: string; contextId?: string; tocId?: string; agentTaskId?: string; request: number;
};
export type FileFocus = { sessionId: string; path: string; line?: number; request: number };
export type SubagentFocus = { sessionId: string; taskId: string; request: number };
/**
 * "terminal" is the last shell and "aside" the last side conversation, or a new one; "leave-terminal" goes back to
 * what was shown before it.
 */
export type RequestedTab = InspectorTab | `page:${string}` | `aside:${string}` | "aside" | "terminal" | "leave-terminal";
export type TabRequest = { tab: RequestedTab; request: number };

const next = (previous: { request: number } | null | undefined) => (previous?.request ?? 0) + 1;

/**
 * Requests to scroll the conversation to a call, open a file in the inspector,
 * open a subagent's details there, or switch inspector tab. Each carries a counter so asking for the same target
 * twice still moves the view. Requests belong to one session and are dropped
 * when another session opens.
 */
export function useFocusRequests(selected: string | null) {
  const [owner, setOwner] = useState(selected);
  const [callFocus, setCallFocus] = useState<CallFocus | null>(null);
  const [fileFocus, setFileFocus] = useState<FileFocus | null>(null);
  const [tabRequest, setTabRequest] = useState<TabRequest | undefined>(undefined);
  const [subagentFocus, setSubagentFocus] = useState<SubagentFocus | null>(null);
  if (owner !== selected) {
    setOwner(selected);
    setCallFocus(null);
    setFileFocus(null);
    setTabRequest(undefined);
    setSubagentFocus(null);
  }

  const revealCall = useCallback((sessionId: string, target: Omit<CallFocus, "sessionId" | "request">) => {
    setCallFocus((previous) => ({ sessionId, ...target, request: next(previous) }));
  }, []);
  const focusFile = useCallback((sessionId: string, path: string, line?: number) => {
    setFileFocus((previous) => ({ sessionId, path, line, request: next(previous) }));
  }, []);
  const clearFileFocus = useCallback(() => setFileFocus(null), []);
  const showTab = useCallback((tab: RequestedTab) => {
    setTabRequest((previous) => ({ tab, request: next(previous) }));
  }, []);
  const focusSubagent = useCallback((sessionId: string, taskId: string) => {
    setSubagentFocus((previous) => ({ sessionId, taskId, request: next(previous) }));
  }, []);

  return {
    callFocus, fileFocus: fileFocus?.sessionId === selected ? fileFocus : null, tabRequest, subagentFocus,
    revealCall, focusFile, clearFileFocus, showTab, focusSubagent,
  };
}

/**
 * What the conversation can open in the inspector: a file, a subagent's details, or a tab.
 * Every message reads these, so they keep their identity while the page around them renders.
 */
export function useInspectorLinks(
  selected: string | null,
  { focusFile, focusSubagent, showTab }: ReturnType<typeof useFocusRequests>,
  openInspector: () => void,
) {
  const openFileAt = useCallback((path: string, line?: number) => {
    if (!selected) return;
    focusFile(selected, path, line);
    openInspector();
  }, [selected, focusFile, openInspector]);
  const openSubagent = useCallback((taskId: string) => {
    if (!selected) return;
    focusSubagent(selected, taskId);
    openInspector();
  }, [selected, focusSubagent, openInspector]);
  const showInspectorTab = useCallback((tab: Exclude<RequestedTab, "files">) => {
    showTab(tab);
    openInspector();
  }, [showTab, openInspector]);
  const openPage = useCallback((url: string) => showInspectorTab(`page:${url}`), [showInspectorTab]);
  useLocalPageLinks(selected ? openPage : null);
  return { openFileAt, openSubagent, showInspectorTab };
}

/** The ring opens the side panel at what the context holds, and closes it when that is on screen. */
export function contextToggle(
  panel: { open: boolean; tab: TabId; close: () => void }, showTab: (tab: "context") => void,
) {
  const shown = panel.open && panel.tab === "context";
  return { shown, onToggle: () => (shown ? panel.close() : showTab("context")) };
}
