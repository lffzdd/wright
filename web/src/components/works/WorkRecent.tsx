import { useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { formatTokens } from "../../numbers";
import type { SessionSummary, Work, WorksRecent } from "../../types";
import { rowTime } from "../session/session";
import { Icon } from "../ui/Icon";
import { recentRows, type RecentRow } from "./recentRows";

const POLL_MS = 10_000;

/** The conversations that are listed anyway, and how to open one. */
export type RecentSource = { sessions: SessionSummary[]; openSession: (sessionId: string) => Promise<void> };

/** What a work did last in this project; none for one that did nothing here yet. */
export function useWorkRecent(work: Work, projectId: string | null, sessions: SessionSummary[]) {
  const [recent, setRecent] = useState<{ projectId: string; answer: WorksRecent } | null>(null);
  useEffect(() => {
    if (!projectId) return undefined;
    let live = true;
    const load = () => {
      api.worksRecent(projectId).then((answer) => { if (live) setRecent({ projectId, answer }); }, () => undefined);
    };
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [projectId]);
  const answer = recent && recent.projectId === projectId ? recent.answer : null;
  return {
    rows: recentRows(work.id, projectId, sessions, answer?.schedules ?? []),
    tokens: answer?.tokens[work.id] ?? 0,
  };
}

/** The last things a work did, those that need someone first. */
export function WorkRecent({ rows, tokens, projectId, openSession, onEdit, onError }: {
  rows: RecentRow[];
  tokens: number;
  projectId: string | null;
  openSession: (sessionId: string) => Promise<void>;
  /** Opens the workbench, where the schedule of a run that left nothing to read is. */
  onEdit?: () => void;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const open = async (row: RecentRow) => {
    try {
      if (row.sessionId) await openSession(row.sessionId);
      else if (row.runId && projectId) await openSession((await api.openRun(projectId, row.runId)).session_id);
      else onEdit?.();
    } catch (error) { onError(error); }
  };
  return <section className="work-recent" aria-label={tr("web.work.recent")}>
    <header><h2>{tr("web.work.recent")}</h2>
      {tokens > 0 && <span title={tr("web.work.recent_tokens_hint")}>
        {tr("web.work.recent_tokens", { count: formatTokens(tokens) })}</span>}
    </header>
    <ul>{rows.map((row) => <li key={row.key}>
      <button type="button" onClick={() => { void open(row); }} disabled={!row.sessionId && !row.runId && !onEdit}>
        {row.scheduled && <Icon name="clock" size={14} />}
        <b>{row.title}</b>
        {row.label && <em data-tone={row.tone}>{tr(row.label, { count: row.count ?? 0 })}</em>}
        {row.reason && <span title={row.reason}>{row.reason}</span>}
        <time>{rowTime(row.at)}</time>
      </button>
    </li>)}</ul>
  </section>;
}
