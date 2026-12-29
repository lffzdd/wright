import { useEffect } from "react";
import type { ViewState } from "../types";

/**
 * "(n) Wright" while n sessions wait on an approval or answer. The open
 * session's own stream is fresher than the list, so it decides for itself.
 */
export function tabTitle(
  sessions: Array<{ session_id: string; pending_interactions?: number }>, open: ViewState | null,
): string {
  const waiting = new Set(sessions.filter((item) => item.pending_interactions).map((item) => item.session_id));
  if (open?.pending_interactions.length) waiting.add(open.session.session_id);
  else if (open) waiting.delete(open.session.session_id);
  return waiting.size ? `(${waiting.size}) Wright` : "Wright";
}

/** Keeps the tab's title: a tab in the background still says that something waits. */
export function useTabTitle(...[sessions, open]: Parameters<typeof tabTitle>): void {
  useEffect(() => { document.title = tabTitle(sessions, open); }, [sessions, open]);
}

const ENDING = new Set(["closing", "closed"]);

/** What the composer shows for the connection: a preview never sends, and an ending session is closed. */
export function composerConnection(state: ViewState, preview: boolean): ViewState["connection"] {
  if (preview) return "connected";
  const { lifecycle, status } = state.session;
  return ENDING.has(lifecycle ?? "") || ENDING.has(status ?? "") ? "closed" : state.connection;
}

/** Copies plain text to the clipboard when the browser exposes the API. */
export async function copyText(text: string): Promise<void> {
  if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
  await navigator.clipboard.writeText(text);
}

/** Respects both the OS reduced-motion setting and the console's own calm mode. */
export function scrollBehavior(): ScrollBehavior {
  const calm = typeof document !== "undefined" && document.documentElement.hasAttribute("data-calm");
  const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  return calm || reduced ? "auto" : "smooth";
}

/** Saves text as a Markdown file through the browser's download. */
export function downloadText(fileName: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/** Runs `close` when `open`; says whether it did, for the Escape chain. */
export const closeIf = (open: boolean, close: () => void) => {
  if (open) close();
  return open;
};
