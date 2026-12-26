import { useState, useSyncExternalStore } from "react";
import { CONVERSATION_WIDTH_MIN, INSPECTOR_WIDTH_MIN } from "../components/inspector/inspectorWidth";
import type { useWorkspaceLayout } from "./useWorkspaceLayout";

/** The changes, and a page made for a window of its own. */
const needsRoom = (tab: string | null) => tab === "changes" || Boolean(tab?.startsWith("page:"));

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
 * Reviewing changes, or a page, takes half the window: the inspector widens and the session list folds away until the
 * review ends. Both are for the review only, so the saved widths and the saved list come back by themselves. Going on
 * to a file, a terminal or another tab keeps the room, so the tabs stay where they are; the overview ends the review.
 */
export function useReviewLayout(layout: ReturnType<typeof useWorkspaceLayout>, shown: boolean) {
  const { compactViewport, inspectorOpen, inspectorView: { tab, lower } } = layout;
  const possible = shown && inspectorOpen && !compactViewport;
  const [reviewing, setReviewing] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const [chosen, setChosen] = useState(storedWidth);
  const next = possible && (needsRoom(tab) || needsRoom(lower) || (reviewing && tab !== "task"));
  if (next !== reviewing) {
    setReviewing(next);
    setListOpen(false);
  }
  const viewport = useSyncExternalStore(onResize, () => window.innerWidth);
  if (!next) return { ...layout, reviewing: false, inspectorMax: undefined };

  const list = listOpen ? layout.sidebarWidth : 0;
  const max = Math.max(INSPECTOR_WIDTH_MIN, viewport - list - CONVERSATION_WIDTH_MIN);
  const fit = (width: number) => Math.min(max, Math.max(INSPECTOR_WIDTH_MIN, Math.round(width)));
  return {
    ...layout,
    reviewing: true,
    inspectorMax: max,
    sidebarOpen: listOpen,
    toggleRail: () => setListOpen((open) => !open),
    inspectorWidth: fit(chosen ?? (viewport - list) / 2),
    setInspectorWidth: (width: number) => setChosen(fit(width)),
    commitInspectorWidth: (width: number) => { setChosen(fit(width)); storeWidth(fit(width)); },
  };
}
