import { useCallback, useRef, useState, type MutableRefObject } from "react";
import { api } from "../api";
import type { SessionSummary } from "../types";
import { isRun } from "./useRunOnScreen";
import type { Browsing } from "./useSessionStream";

const viewedKey = (project: string) => `wright.viewed.${project}`;

/**
 * The session to reopen after a reload: the one last viewed in this project,
 * else its most recently saved one.
 */
export function restorableSession(items: SessionSummary[], project: string): SessionSummary | undefined {
  const remembered = project ? localStorage.getItem(viewedKey(project)) : null;
  const own = items.filter((item) => !item.project_id || item.project_id === project);
  const latest = [...own].sort((left, right) => String(right.talked_at || "").localeCompare(String(left.talked_at || "")))[0];
  return own.find((item) => item.session_id === remembered) ?? latest;
}

/** The scheduled run last read in this project, if that was the last view; it is in no list. */
export async function restorableRun(items: SessionSummary[], project: string): Promise<SessionSummary | undefined> {
  const id = project ? localStorage.getItem(viewedKey(project)) : null;
  if (!id || !isRun(id) || items.some((item) => item.session_id === id)) return undefined;
  const beside = await api.scheduledRun(project, id).catch(() => null);
  return beside?.runs.some((run) => run.id === id && run.openable)
    ? { session_id: id, project_id: project, active: false } as SessionSummary : undefined;
}

/**
 * The session list and which session the main area shows. `browsing` says how:
 * a live session streams events, a preview only reads a saved checkpoint, and
 * a draft has no session yet.
 */
export function useSessionList({ launchId, launchRoot, projectKey }: {
  launchId: MutableRefObject<string | null>;
  launchRoot: MutableRefObject<string | undefined>;
  projectKey: () => string;
}) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [browsing, setBrowsing] = useState<Browsing>("draft");
  const generation = useRef(0);
  const chosen = useRef(false);

  const refreshSessions = useCallback(async () => {
    const request = ++generation.current;
    const items = (await api.sessions(true)).map((item) => ({
      ...item,
      project_id: item.project_id ?? launchId.current ?? undefined,
      project_root: item.project_root ?? launchRoot.current,
    }));
    if (request === generation.current) setSessions(items);
    return items;
  }, [launchId, launchRoot]);

  const remember = useCallback((sessionId: string | null) => {
    const key = projectKey();
    if (!key) return;
    if (sessionId) localStorage.setItem(viewedKey(key), sessionId);
    else localStorage.removeItem(viewedKey(key));
  }, [projectKey]);

  /** Shows a session; `live` streams it, otherwise it opens as a read-only preview. */
  const showSession = useCallback((sessionId: string, live: boolean) => {
    chosen.current = true;
    remember(sessionId);
    setBrowsing(live ? "live" : "preview");
    setSelected(sessionId);
  }, [remember]);

  const showDraft = useCallback(() => {
    chosen.current = true;
    setBrowsing("draft");
    setSelected(null);
  }, []);

  /** Whether a view was picked since the page opened, so that loading it does not replace the pick. */
  const viewChosen = useCallback(() => chosen.current, []);

  /** Updates a listed session's title without waiting for the next refresh. */
  const relabelListed = useCallback((sessionId: string, title: string) => {
    setSessions((items) => items.map((item) => item.session_id === sessionId ? { ...item, user_goal: title } : item));
  }, []);

  return {
    sessions, selected, browsing, setBrowsing, setSelected, refreshSessions,
    remember, showSession, showDraft, viewChosen, relabelListed,
  };
}
