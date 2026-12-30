import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { GitStatus, SessionSummary, ViewState } from "../types";

/** Requests this close together share one read; a slow repository is asked less often. */
export const SETTLE_MS = 800;
export const RETRY_MS = 5_000;
const MAX_GAP_MS = 30_000;

type Show = (update: (previous: GitStatus | null) => GitStatus | null) => void;

/**
 * Reads one directory's status when asked, at most one read at a time and never one per request.
 * A single failed read keeps the last number and tries again; a second one shows it as unknown.
 */
export function gitStatusReader(read: () => Promise<GitStatus>, show: Show) {
  let timer: number | undefined;
  let reading = false;
  let again = false;
  let stopped = false;
  let failures = 0;
  let gap = SETTLE_MS;
  const request = () => {
    if (stopped) return;
    if (reading) { again = true; return; }
    timer ??= window.setTimeout(run, gap);
  };
  const failed = (status: GitStatus | null) => {
    failures += 1;
    const first = failures === 1;
    show((previous) => {
      const base = status ?? previous;
      return base && { ...base, uncommitted_count: first ? previous?.uncommitted_count ?? null : null };
    });
    if (!first) return;
    gap = RETRY_MS;
    again = true;
  };
  function run() {
    window.clearTimeout(timer);
    timer = undefined;
    reading = true;
    const started = Date.now();
    read().then((status) => {
      if (stopped) return;
      gap = Math.min(MAX_GAP_MS, Math.max(SETTLE_MS, 2 * (Date.now() - started)));
      if (status.git && typeof status.uncommitted_count !== "number") { failed(status); return; }
      failures = 0;
      show(() => status);
    }).catch(() => { if (!stopped) failed(null); }).finally(() => {
      reading = false;
      if (!again) return;
      again = false;
      request();
    });
  }
  /** For the console's own Git actions: reads now, unless a read is already on its way. */
  const requestNow = () => {
    if (stopped) return;
    if (reading) again = true;
    else run();
  };
  return { request, requestNow, stop: () => { stopped = true; window.clearTimeout(timer); } };
}

const same = (a: GitStatus | null, b: GitStatus | null) =>
  a?.git === b?.git && a?.branch === b?.branch && a?.uncommitted_count === b?.uncommitted_count;

/** Sessions in the project's own directory share it, so a branch switched in one is right in all of them. */
function directoryOf(session: SessionSummary | undefined, projectId: string | null): string {
  if (!session) return `project:${projectId ?? ""}`;
  const shared = session.environment === "local" && session.execution_root === session.project_root;
  return shared ? `project:${session.project_id ?? projectId ?? ""}` : `session:${session.session_id}`;
}

const BUSY = new Set(["running", "queued", "waiting_for_input", "cancelling"]);

/**
 * The branch and uncommitted-file count of the directory in view: the open session's own one (its
 * worktree, when it has one), else the project's. One number for the header and the inspector.
 *
 * It is read again after tools and turns that may have changed files, after a command in the
 * console's terminal, after a reconnect, and when the window is back in front.
 */
export function useGitStatus({ state, projectId, shellsBusy, launch }: {
  state: ViewState | null;
  /** The project in view, or null while the page is loading. */
  projectId: string | null;
  shellsBusy: boolean;
  /** The launch project, when it is the one in view: what is known until Git has answered. */
  launch?: { branch?: unknown; git?: boolean } | null;
}) {
  // Kept per directory, so going back to one shows its last number until the new one arrives.
  const [known, setKnown] = useState<Record<string, GitStatus | null>>({});
  const sessionId = state?.session.session_id;
  const owner = state && !state.session.active ? state.session.project_id : undefined;
  const key = directoryOf(state?.session, projectId);
  const reader = useRef<ReturnType<typeof gitStatusReader> | null>(null);

  useEffect(() => {
    if (!sessionId && !projectId) return;
    const current = gitStatusReader(
      () => sessionId ? api.sessionGit(sessionId, owner) : api.workspaceGit(String(projectId)),
      (update) => setKnown((all) => {
        const previous = all[key] ?? null;
        const next = update(previous);
        return same(previous, next) ? all : { ...all, [key]: next };
      }),
    );
    reader.current = current;
    current.requestNow();
    const back = () => { if (!document.hidden) current.request(); };
    window.addEventListener("focus", back);
    document.addEventListener("visibilitychange", back);
    return () => {
      current.stop();
      reader.current = null;
      window.removeEventListener("focus", back);
      document.removeEventListener("visibilitychange", back);
    };
  }, [key, sessionId, owner, projectId]);

  // A page nobody is looking at does not run Git; coming back to it reads once.
  const refresh = useCallback(() => { if (!document.hidden) reader.current?.request(); }, []);
  const refreshNow = useCallback(() => reader.current?.requestNow(), []);

  const revision = state?.files_revision;
  useEffect(() => { if (revision !== undefined) refresh(); }, [revision, refresh]);

  // Each of these matters when it ends; events missed while disconnected end with the connection's return.
  const turnBusy = BUSY.has(state?.session.execution ?? "");
  const away = state?.connection === "reconnecting" || state?.connection === "disconnected";
  const last = useRef({ key, turnBusy, shellsBusy, away });
  useEffect(() => {
    const before = last.current;
    last.current = { key, turnBusy, shellsBusy, away };
    if (before.key !== key) return;
    const ended = (before.turnBusy && !turnBusy) || (before.shellsBusy && !shellsBusy) || (before.away && !away);
    if (ended) refresh();
  }, [key, turnBusy, shellsBusy, away, refresh]);

  const status = known[key] ?? null;
  const branch = String(status?.branch ?? state?.session.branch_name ?? state?.session.git_branch ?? launch?.branch ?? "");
  const repo = status?.git ?? launch?.git ?? Boolean(branch);
  return { branch, repo, uncommitted: status?.uncommitted_count ?? null, refresh, refreshNow };
}
