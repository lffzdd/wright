import { useState, useSyncExternalStore } from "react";
import { CONVERSATION_WIDTH_MIN, INSPECTOR_WIDTH_MIN } from "../components/inspector/inspectorWidth";
import type { ViewState } from "../types";
import type { useWorkspaceLayout } from "./useWorkspaceLayout";

/** The changes, and a page made for a window of its own. */
const needsRoom = (tab: string) => tab === "changes" || tab.startsWith("page:");

/** Non-Git sessions with no recorded edits have nothing to review in half the window. */
export function hasReviewableChanges(
  git: { branch: string; uncommitted: number | null }, state: ViewState | null,
): boolean {
  return Boolean(
    git.branch || git.uncommitted
    || state?.timeline?.some((item) => item.kind === "edit" || Boolean(item.turn_changes?.count)),
  );
}

const WIDTH_KEY = "wright.review.width";

function onResize(changed: () => void) {
  window.addEventListener("resize", changed);
  return () => window.removeEventListener("resize", changed);
}

function storedWidth(): number | null {
  try { return Number(localStorage.getItem(WIDTH_KEY)) || null; } catch { return null; }
}

function storeWidth(width: number) {
  try { localStorage.setItem(WIDTH_KEY, String(width)); } catch { /* storage unavailable */ }
}

/**
 * Reviewing changes, a page, or two tabs side by side takes half the window: the inspector widens and the session list
 * folds away until the review ends. Both are for the review only, so the saved widths and the saved list come back by
 * themselves. Going on to a file, a terminal or another tab keeps the room, so the tabs stay where they are; the
 * overview ends the review.
 */
export function useReviewLayout(
  layout: ReturnType<typeof useWorkspaceLayout>,
  shown: boolean,
  sessionId?: string | null,
  allowChangesReview = true,
) {
  const { compactViewport, inspectorCompact, inspectorOpen, inspectorView: { tab, beside, columns, owner } } = layout;
  const inspectorAsDrawer = inspectorCompact ?? compactViewport;
  const possible = shown && inspectorOpen && !inspectorAsDrawer;
  const [lastSession, setLastSession] = useState(sessionId);
  const [reviewing, setReviewing] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const [chosen, setChosen] = useState(storedWidth);
  const switched = sessionId !== lastSession;
  if (switched) {
    setLastSession(sessionId);
    if (reviewing) setReviewing(false);
    if (listOpen) setListOpen(false);
  }
  // Ignore tabs still reported by the previous session before the new Inspector commits its own tab.
  const stale = Boolean(sessionId && owner && owner !== sessionId);
  const activeTab = stale ? "task" : tab;
  const wantsRoom = (id: string) => (id === "changes" ? allowChangesReview : needsRoom(id));
  const keepReview = !switched && reviewing && activeTab !== "task";
  const others = !stale && (columns || beside.some(wantsRoom));
  const next = possible && (wantsRoom(activeTab) || others || keepReview);
  if (next !== reviewing && !switched) {
    setReviewing(next);
    setListOpen(false);
  }
  const viewport = useSyncExternalStore(onResize, () => window.innerWidth);
  if (!next) return { ...layout, reviewing: false, inspectorMax: undefined };

  const list = !compactViewport && listOpen ? layout.sidebarWidth : 0;
  const max = Math.max(INSPECTOR_WIDTH_MIN, viewport - list - CONVERSATION_WIDTH_MIN);
  const fit = (width: number) => Math.min(max, Math.max(INSPECTOR_WIDTH_MIN, Math.round(width)));
  return {
    ...layout,
    reviewing: true,
    inspectorMax: max,
    sidebarOpen: listOpen,
    toggleRail: compactViewport ? layout.toggleRail : () => setListOpen((open) => !open),
    inspectorWidth: fit(chosen ?? (viewport - list) / 2),
    setInspectorWidth: (width: number) => setChosen(fit(width)),
    commitInspectorWidth: (width: number) => { setChosen(fit(width)); storeWidth(fit(width)); },
  };
}
