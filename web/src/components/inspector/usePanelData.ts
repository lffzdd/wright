import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { GitChange, Grants, ViewState } from "../../types";

/**
 * The uncommitted files, which mark the tree and are named on the overview. `watched` reads them again as the
 * session moves on; while the Changes panel is shown it reads its own list and hands it over with `setChanges`.
 */
export function useUncommitted({ sessionId, state, uncommitted, readable, watched, readChanges }: {
  sessionId: string; state: ViewState; uncommitted: number | null; readable: boolean; watched: boolean;
  readChanges: () => Promise<{ changes: GitChange[] }>;
}) {
  const [changes, setChanges] = useState<GitChange[] | null>(null);
  const generation = useRef(0);
  const historyOnly = !state.session.active;
  useEffect(() => { ++generation.current; setChanges(null); }, [sessionId, historyOnly]);
  const execution = state.session.execution ?? state.session.status;
  useEffect(() => {
    // An answer still under way is older than what the Changes panel is about to read.
    const request = ++generation.current;
    if (!watched || !readable) return;
    readChanges().then((result) => {
      if (generation.current === request) setChanges(result.changes);
    }).catch(() => { if (generation.current === request) setChanges(null); });
  }, [watched, readable, readChanges, execution, state.connection, uncommitted]);
  return [changes, setChanges] as const;
}

/** What the session may do, read while its panel is shown. */
export function useGrants(sessionId: string, state: ViewState, shown: boolean) {
  const [grants, setGrants] = useState<Grants | null>(null);
  const [error, setError] = useState("");
  const live = Boolean(state.session.active);
  useEffect(() => { setGrants(null); setError(""); }, [sessionId]);
  useEffect(() => {
    if (!shown) return;
    let current = true;
    setError("");
    api.grants(sessionId).then((result) => {
      if (current) { setGrants(result); setError(""); }
    }).catch((reason) => { if (current) setError(String(reason)); });
    return () => { current = false; };
  }, [
    shown, sessionId, live, state.session.permission_mode, state.session.interaction_mode,
    state.permissions_revision, state.connection, state.pending_interactions,
  ]);
  return { grants, setGrants, error };
}

/** Where a session's skills and context details are read; stable per session, so each is fetched once. */
export function useContextLoaders(sessionId: string, wake: () => Promise<unknown>) {
  const loadDetail = useCallback(
    (query: Parameters<typeof api.contextDetail>[1]) => api.contextDetail(sessionId, query), [sessionId]);
  const loadRequest = useCallback((raw?: boolean) => api.contextRequest(sessionId, raw), [sessionId]);
  const loadSkills = useCallback(() => api.skills(sessionId).then((result) => result.skills), [sessionId]);
  const onToggleSkill = useCallback(async (id: string, enabled: boolean) => {
    await wake();
    return (await api.setSkill(sessionId, id, enabled)).skills;
  }, [sessionId, wake]);
  return { loadDetail, loadRequest, loadSkills, onToggleSkill };
}
