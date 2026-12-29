import { useEffect } from "react";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import { formatTokens } from "../../numbers";
import type { SessionSummary, Work } from "../../types";
import { rowTime } from "../session/session";
import { Icon } from "../ui/Icon";
import { recentRows, type RecentRow } from "./recentRows";

/** The conversations that are listed anyway, how to open one, and how the schedules went. */
export type RecentSource = {
  sessions: SessionSummary[];
  openSession: (sessionId: string) => Promise<void>;
  runs: ScheduledRuns;
};

/** What a work did last in this project; none for one that did nothing here yet. */
export function useWorkRecent(work: Work, projectId: string | null, { sessions, runs }: RecentSource) {
  const { schedules, tokens, see } = runs;
  // What went well is seen once it is listed here. What went wrong stays until someone opens it.
  const listed = schedules.flatMap(({ work: by, news }) => by === work.id && news?.kind === "done" ? [news.run_id] : []);
  const done = listed.join(" ");
  useEffect(() => {
    if (!done) return undefined;
    const look = () => { if (!document.hidden) done.split(" ").forEach(see); };
    look();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [done, see]);
  return { rows: recentRows(work.id, projectId, sessions, schedules), tokens: tokens[work.id] ?? 0 };
}

/** The last things a work did, those that need someone first. */
export function WorkRecent({ work, rows, tokens, source, onError }: {
  work: Work;
  rows: RecentRow[];
  tokens: number;
  source: RecentSource;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const open = (row: RecentRow) => {
    if (row.sessionId) source.openSession(row.sessionId).catch(onError);
    else if (row.run) void source.runs.open(work.id, row.run);
  };
  return <section className="work-recent" aria-label={tr("web.work.recent")}>
    <header><h2>{tr("web.work.recent")}</h2>
      {tokens > 0 && <span title={tr("web.work.recent_tokens_hint")}>
        {tr("web.work.recent_tokens", { count: formatTokens(tokens) })}</span>}
    </header>
    <ul>{rows.map((row) => <li key={row.key}>
      <button type="button" onClick={() => open(row)}>
        {row.scheduled && <Icon name="clock" size={14} />}
        <b>{row.title}</b>
        {row.label && <em data-tone={row.tone}>{tr(row.label, { count: row.count ?? 0 })}</em>}
        {row.reason && <span title={row.reason}>{row.reason}</span>}
        <time>{rowTime(row.at)}</time>
      </button>
    </li>)}</ul>
  </section>;
}
