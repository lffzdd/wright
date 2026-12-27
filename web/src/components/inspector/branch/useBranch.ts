import { useCallback, useEffect, useRef, useState } from "react";
import { branchApi, type BranchState, type PullRequest } from "./branchApi";

/** GitHub is asked this often while checks run, and else while the panel is only open. */
const SOON_MS = 20_000;
const LATER_MS = 120_000;

const unsettled = (found: PullRequest | null) => !!found && found.state === "open"
  && (found.merge === "unknown" || found.checks.some((check) => check.state === "running"));

/**
 * The session's branch, and its pull request once it is on the remote. Both are read again when
 * `changed` does; the pull request also from time to time while the page is in view.
 */
export function useBranch(sessionId: string, busy: boolean, changed: unknown) {
  const [state, setState] = useState<BranchState | null>(null);
  const [pullRequest, setPullRequest] = useState<PullRequest | null>(null);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  const shown = useRef(sessionId);
  shown.current = sessionId;
  const reload = useCallback(() => setRound((count) => count + 1), []);

  useEffect(() => { setState(null); setPullRequest(null); setError(""); }, [sessionId]);
  useEffect(() => {
    if (busy) return;
    let gone = false;
    branchApi.state(sessionId).then((value) => { if (!gone) setState(value); }).catch(() => undefined);
    return () => { gone = true; };
  }, [sessionId, busy, changed, round]);

  const pushed = !!state?.pushed && !!state.base;
  const unpushed = state?.unpushed;
  const wait = unsettled(pullRequest) ? SOON_MS : LATER_MS;
  useEffect(() => {
    if (!pushed || busy) return;
    let gone = false;
    const read = () => {
      if (document.visibilityState === "hidden") return;
      branchApi.pullRequest(sessionId).then((value) => {
        if (gone) return;
        setPullRequest(value.pull_request);
        setError("");
      }).catch((reason) => { if (!gone) setError(reason instanceof Error ? reason.message : String(reason)); });
    };
    read();
    document.addEventListener("visibilitychange", read);
    const timer = window.setInterval(read, wait);
    return () => { gone = true; window.clearInterval(timer); document.removeEventListener("visibilitychange", read); };
  }, [sessionId, pushed, unpushed, busy, changed, round, wait]);

  /** Whether the session is still the one an answer was asked for. */
  const current = useCallback((id: string) => shown.current === id, []);
  return { state, pullRequest: pushed ? pullRequest : null, error: pushed ? error : "", reload, current };
}
