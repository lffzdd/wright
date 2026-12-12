import { useCallback, useState } from "react";
import type { InspectorTab } from "../components/inspector/Inspector";

export type CallFocus = {
  sessionId: string; callId?: string; contextId?: string; tocId?: string; agentTaskId?: string; request: number;
};
export type FileFocus = { sessionId: string; path: string; line?: number; request: number };
export type TabRequest = { tab: InspectorTab; request: number };

const next = (previous: { request: number } | null | undefined) => (previous?.request ?? 0) + 1;

/**
 * Requests to scroll the conversation to a call, open a file in the inspector,
 * or switch inspector tab. Each carries a counter so asking for the same target
 * twice still moves the view. Requests belong to one session and are dropped
 * when another session opens.
 */
export function useFocusRequests(selected: string | null) {
  const [owner, setOwner] = useState(selected);
  const [callFocus, setCallFocus] = useState<CallFocus | null>(null);
  const [fileFocus, setFileFocus] = useState<FileFocus | null>(null);
  const [tabRequest, setTabRequest] = useState<TabRequest | undefined>(undefined);
  if (owner !== selected) {
    setOwner(selected);
    setCallFocus(null);
    setFileFocus(null);
    setTabRequest(undefined);
  }

  const revealCall = useCallback((sessionId: string, target: Omit<CallFocus, "sessionId" | "request">) => {
    setCallFocus((previous) => ({ sessionId, ...target, request: next(previous) }));
  }, []);
  const focusFile = useCallback((sessionId: string, path: string, line?: number) => {
    setFileFocus((previous) => ({ sessionId, path, line, request: next(previous) }));
  }, []);
  const clearFileFocus = useCallback(() => setFileFocus(null), []);
  const showTab = useCallback((tab: InspectorTab) => {
    setTabRequest((previous) => ({ tab, request: next(previous) }));
  }, []);

  return { callFocus, fileFocus, tabRequest, revealCall, focusFile, clearFileFocus, showTab };
}
