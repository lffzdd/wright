import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { useRunOnScreen } from "./useRunOnScreen";
import type { RunNews, SessionSummary, WorksRecent } from "../types";

const POLL_MS = 10_000;

type Shown = { projectId: string; answer: WorksRecent };

/** How the schedules of a project went, what of it nobody has seen yet, and a notice when one goes wrong. */
export function useScheduledRuns(
  /** Empty until it is known. */
  projectId: string,
  notify: boolean,
  /** What is on screen, and what the sidebar lists; false while a page covers it. */
  list: { selected: string | null; sessions: SessionSummary[] } | false,
  openSession: (sessionId: string) => Promise<void>,
  /** Opens the workbench, where the schedule of a run that left nothing to read is. */
  { onEdit }: { onEdit?: (work: string) => void },
  onError: (error: unknown) => void,
) {
  const tr = useT();
  const [shown, setShown] = useState<Shown | null>(null);
  /** Seen here, also while an answer that does not know it yet is on its way. */
  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    if (!projectId) return undefined;
    let live = true;
    const load = () => {
      api.worksRecent(projectId).then((answer) => { if (live) setShown({ projectId, answer }); }, () => undefined);
    };
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [projectId]);

  const see = useCallback((runId: string) => {
    if (!projectId) return;
    setSeen((now) => new Set(now).add(runId));
    api.seeRun(projectId, runId).catch(() => undefined);
  }, [projectId]);
  const answer = shown && shown.projectId === projectId ? shown.answer : null;
  const schedules = (answer?.schedules ?? []).map((row) => (
    row.news && seen.has(row.news.run_id) ? { ...row, news: null } : row
  ));
  const open = async (work: string, run: { run_id: string; openable: boolean }) => {
    if (!projectId) return;
    // One that still goes on is not over with a look at it.
    if (schedules.some(({ news }) => news?.run_id === run.run_id)) see(run.run_id);
    try {
      if (run.openable) await openSession(run.run_id);
      else onEdit?.(work);
    } catch (error) { onError(error); }
  };

  const listed = list && list.sessions.some((session) => session.session_id === list.selected);
  const onScreen = useRunOnScreen(projectId, list ? list.selected : null, listed, schedules, see);

  // What was there when the page opened is in the sidebar already.
  const told = useRef<{ projectId: string; runs: Set<string> } | null>(null);
  const tell = useEffectEvent((next: Shown) => {
    const wrong = next.answer.schedules.filter((row) => row.news && row.news.kind !== "done");
    const before = told.current?.projectId === next.projectId ? told.current.runs : null;
    told.current = {
      projectId: next.projectId, runs: new Set([...before ?? [], ...wrong.map((row) => (row.news as RunNews).run_id)]),
    };
    if (!before || !notify || typeof Notification === "undefined" || Notification.permission !== "granted") return;
    for (const { name, work, news } of wrong) {
      // One that goes wrong again and again, unseen, was told of the first time.
      if (!news || news.count > 1 || before.has(news.run_id)) continue;
      const notice = new Notification(tr(`web.notifications.run_${news.kind}`, { name }), {
        body: news.error || news.question || tr("web.work.recent_refused", { count: news.refused }),
      });
      notice.onclick = () => { window.focus(); void open(work, news); };
    }
  });
  useEffect(() => { if (shown) tell(shown); }, [shown]);

  return { schedules, tokens: answer?.tokens ?? {}, see, open, onScreen };
}

export type ScheduledRuns = ReturnType<typeof useScheduledRuns>;
