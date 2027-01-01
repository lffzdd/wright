import { DEFAULT_WORK } from "../../app/useWorkEditor";
import { t } from "../../i18n";
import type { SessionSummary, WorksRecent } from "../../types";
import { rowState, sessStatus, talkedAt, type RowStatus } from "../session/sessionState";
import { sessionTitle } from "../session/session";

/** So many are shown; the sidebar and the schedules have the rest. */
const MOST = 4;

export type RecentRow = {
  key: string;
  title: string;
  scheduled?: boolean;
  /** Text key of what became of it, when that needs a look. */
  label?: string;
  count?: number;
  tone?: "wait" | "bad" | "live";
  reason?: string;
  at?: string;
  /** What a click opens: a conversation, or a run, which becomes one when it was kept. */
  sessionId?: string;
  run?: { run_id: string; openable: boolean };
  /** Lower comes first. */
  rank: number;
  time: number;
};

const TONES: Partial<Record<RowStatus, RecentRow["tone"]>> = {
  waiting: "wait", error: "bad", running: "live", queued: "live", interrupted: "wait",
};
const GOING = ["queued", "dispatched", "running", "waiting_retry"];

function ofSession(session: SessionSummary): RecentRow {
  const status = sessStatus(rowState(session), Boolean(session.pending_interactions));
  return {
    key: session.session_id, title: sessionTitle(session, t), sessionId: session.session_id, at: session.talked_at,
    label: status === "idle" ? undefined : `web.sess.${status}`, tone: TONES[status],
    rank: status === "waiting" ? 0 : 2, time: talkedAt(session),
  };
}

type Schedule = WorksRecent["schedules"][number];

function outcome({ status, error, refused, question }: Schedule["run"]): Partial<RecentRow> {
  // The last run of a schedule stays in front until one goes well.
  if (status === "failed" || status === "unknown") {
    return { label: "web.work.recent_failed", tone: "bad", reason: error, rank: 1 };
  }
  if (GOING.includes(status)) {
    // One handed out may still wait for the conversation that works in the same folder.
    return { label: `web.panel.run_status.${status === "dispatched" ? "queued" : status}`, tone: "live" };
  }
  if (status === "cancelled") return { label: `web.panel.run_status.${status}` };
  if (refused) return { label: "web.work.recent_refused", count: refused, tone: "wait" };
  if (question) return { label: "web.work.news_asks", tone: "wait", reason: question, rank: 0 };
  return {};
}

function ofSchedule({ id, name, run }: Schedule): RecentRow {
  return {
    key: id, title: name, scheduled: true, run: { run_id: run.id, openable: run.openable },
    at: new Date(run.at * 1000).toISOString(), time: run.at * 1000, rank: 2, ...outcome(run),
  };
}

/** What a work did last in a project: what waits for someone, then what went wrong by itself, then the newest. */
export function recentRows(
  work: string, projectId: string | null, sessions: SessionSummary[], schedules: WorksRecent["schedules"],
): RecentRow[] {
  const here = sessions.filter((session) => !session.project_id || session.project_id === projectId);
  // A run that was opened is a conversation of its own.
  const opened = new Set(here.map((session) => session.session_id));
  return [
    ...here.filter((session) => (session.work || DEFAULT_WORK) === work).map(ofSession),
    ...schedules.filter((row) => row.work === work && !opened.has(row.run.id)).map(ofSchedule),
  ].sort((a, b) => a.rank - b.rank || (a.time === b.time ? 0 : b.time - a.time)).slice(0, MOST);
}
