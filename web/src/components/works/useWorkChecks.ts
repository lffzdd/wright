import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { TimelineItem, ViewState, Work, WorkChecks } from "../../types";
import { splitSentText } from "../session/sentText";
import { startsTurn, summarizeTurns, turnKeys } from "../timeline/turnSummary";

const POLL_MS = 1200;
const messageOf = (reason: unknown) => (reason instanceof Error ? reason.message : String(reason));

const CALLS = new Set<TimelineItem["kind"]>(["tool", "shell", "edit"]);

/** The question a reply answers. Only the first has a cost to compare: later ones carry the talk so far. */
function questionOf(state: ViewState, replyId: string) {
  const timeline = state.timeline ?? [];
  const at = timeline.findIndex((item) => item.id === replyId);
  const asked = timeline.slice(0, at + 1).filter(startsTurn);
  const prompt = splitSentText(asked.at(-1)?.text ?? "").typed.trim();
  if (!prompt) return null;
  const keys = turnKeys(timeline);
  const usage = asked.length === 1 ? summarizeTurns(timeline, keys).get(keys[at]) : undefined;
  const tokens = usage?.inputTokens == null ? undefined : usage.inputTokens + (usage.outputTokens ?? 0);
  // Names the turn, which may have changed files. Not every item of a live talk has a turn id of the server's.
  const call_id = timeline.find((item, index) => keys[index] === keys[at] && CALLS.has(item.kind))?.id;
  return { prompt, session_id: state.session.session_id, answer: timeline[at].text ?? "", call_id, tokens };
}

/** The test questions of the work on the workbench, followed while they are being answered. */
export function useWorkChecks(work: Work, projectId: string | null) {
  const [view, setView] = useState<WorkChecks | null>(null);
  const [error, setError] = useState("");
  const { id } = work;
  const last = useRef(0);
  const take = useCallback((asked: Promise<WorkChecks>) => {
    // An answer that was overtaken by a later one is out of date.
    const mine = ++last.current;
    const current = () => mine === last.current;
    asked.then((next) => { if (current()) { setView(next); setError(""); } })
      .catch((reason: unknown) => { if (current()) setError(messageOf(reason)); });
  }, []);
  // What the work is made of comes with them, so a change to it asks again.
  useEffect(() => {
    const later = setTimeout(() => take(api.workChecks(id, projectId)), 400);
    return () => clearTimeout(later);
  }, [work, id, projectId, take]);
  const running = view?.checks.some(({ state }) => state) ?? false;
  useEffect(() => {
    if (!running) return undefined;
    const again = setInterval(() => take(api.workChecks(id, projectId)), POLL_MS);
    return () => clearInterval(again);
  }, [running, id, projectId, take]);

  return {
    view, error, running,
    keep: (replyId: string, state: ViewState) => {
      const kept = questionOf(state, replyId);
      if (kept) take(api.keepCheck(id, projectId, kept));
    },
    run: (ids?: string[]) => take(api.runChecks(id, projectId, ids)),
    stop: () => take(api.stopChecks(id, projectId)),
    accept: (check: string) => take(api.acceptCheck(id, projectId, check)),
    remove: (check: string) => take(api.removeCheck(id, projectId, check)),
  };
}
export type WorkChecksState = ReturnType<typeof useWorkChecks>;
