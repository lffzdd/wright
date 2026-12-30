import { DEFAULT_WORK } from "../../app/useWorkEditor";
import type { SessionSummary, Work } from "../../types";

// States that are still moving: they get a coloured dot and a word instead of a time.
const LIVE = ["running", "queued", "waiting_for_input", "cancelling"];

/** What a row should say about itself: a live state, a bad outcome, or nothing. */
export function rowState(session: SessionSummary): string {
  const execution = session.execution || "";
  if (session.active && LIVE.includes(execution)) return execution;
  const outcome = session.agent_status || (session.active ? execution : session.status) || "";
  return outcome === "failed" || outcome === "interrupted" ? outcome : "";
}

export function isWorking(session: SessionSummary): boolean {
  return Boolean(session.pending_interactions) || LIVE.includes(rowState(session));
}

/** When it was last talked to; one that has never been saved is newer than any saved one. */
export const talkedAt = (session: SessionSummary) => (
  session.talked_at ? Date.parse(session.talked_at) || 0 : Number.POSITIVE_INFINITY
);

export type RowStatus = "running" | "waiting" | "queued" | "error" | "interrupted" | "idle";

export function sessStatus(state: string, pending?: boolean): RowStatus {
  if (pending) return "waiting";
  if (state === "running" || state === "cancelling") return "running";
  if (state === "waiting_for_input") return "waiting";
  if (state === "queued") return "queued";
  if (state === "failed") return "error";
  if (state === "interrupted") return "interrupted";
  return "idle";
}

/** Its own branch when it has one, else the one that was checked out when it was last saved. */
export const branchOf = (session: SessionSummary) => session.branch_name?.trim() || session.git_branch?.trim() || "";

/** Whether its changes are kept apart from the project's own folder. */
export const inWorktree = (session: SessionSummary) => session.environment === "worktree";

/** The preset a session runs as, unless that is the default. */
export const ownWork = (session: SessionSummary, work?: Work) => (
  session.work && session.work !== DEFAULT_WORK ? work : undefined
);
