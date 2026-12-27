import { useSyncExternalStore } from "react";
import type { Review } from "./findings";

/** What became of a finding: handed to the agent, or set aside. */
export type Settled = "asked" | "dismissed";
type SettledByReview = Record<string, Record<string, Settled>>;
/** A finding the person wants to see in the changes, which may belong to an earlier review. */
export type ReviewTarget = { sessionId: string; review: Review; findingId: string; request: number;
  /** The last review of the conversation at that moment: a newer one takes over. */
  latest?: string;
};

const KEY = "wright.reviews";
/** Reviews to remember; the oldest go first. */
const LIMIT = 40;
const NONE: Record<string, Settled> = {};

function stored(): SettledByReview {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return value && typeof value === "object" ? value as SettledByReview : {};
  } catch { return {}; }
}

let settled: SettledByReview | null = null;
let target: ReviewTarget | null = null;
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const announce = () => listeners.forEach((listener) => listener());
const all = () => settled ??= stored();

/** Records what became of findings; null opens them again. */
export function settle(callId: string, ids: string[], how: Settled | null) {
  const { [callId]: before = NONE, ...others } = all();
  const now = { ...before };
  for (const id of ids) {
    if (how) now[id] = how;
    else delete now[id];
  }
  settled = Object.fromEntries([...Object.entries(others), [callId, now] as const].slice(-LIMIT));
  try { localStorage.setItem(KEY, JSON.stringify(settled)); } catch { /* It still holds until the page is closed. */ }
  announce();
}

export function showFinding(sessionId: string, review: Review, findingId: string, latest?: string) {
  target = { sessionId, review, findingId, latest, request: (target?.request ?? 0) + 1 };
  announce();
}

export const useSettled = (callId: string | undefined) => (
  useSyncExternalStore(subscribe, () => callId ? all()[callId] ?? NONE : NONE));
export const useReviewTarget = () => useSyncExternalStore(subscribe, () => target);

/** For tests: as after the page was loaded again. */
export function forgetReviews() { settled = null; target = null; }
