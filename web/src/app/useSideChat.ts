import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { modelFields } from "../components/composer/effort";
import { makeQuote } from "../components/quote/quotes";
import { withQuote } from "../components/composer/draft";
import type { MessageActions } from "../components/timeline/TurnBlock";
import type { ReasoningEffort, SessionSummary, ViewState } from "../types";
import { withLocalFiles } from "./localFiles";
import { useMessageRewrite } from "./useMessageRewrite";
import { useSessionStream } from "./useSessionStream";
import type { SideChats } from "./useSideChats";
import { useTurnCancel } from "./useTurnCancel";

const NO_SESSIONS: SessionSummary[] = [];
const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

/**
 * One side conversation: a session of its own, opened when its tab is first shown. Beside a main
 * conversation that is only looked at, it is too, until something is asked in it.
 */
export function useSideChat(sideId: string, {
  mainId, live, drafts, toMain, load, onFilesChanged,
}: SideChats) {
  const { updateDraft } = drafts;
  const [opened, setOpened] = useState(false);
  const [wanted, setWanted] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(0);
  const project = useRef<string | null>(null);
  // The server closed it, for example with the main session: opened again while its tab is shown.
  const lost = useCallback(() => setOpened(false), []);
  // What the list says of it changes with its turns.
  const refresh = useCallback(async () => { await load(); return NO_SESSIONS; }, [load]);
  const stream = useSessionStream({
    selected: opened || (wanted && !live) ? sideId : null, browsing: opened ? "live" : "preview",
    setBrowsing: lost, sessions: NO_SESSIONS, workspaceId: project, refreshSessions: refresh,
    draftsRef: drafts.draftsRef, updateDraft, setFatal: setError,
  });
  const { sendCommand, setState } = stream;
  const state = stream.state?.session.session_id === sideId ? stream.state : null;
  const opening = live && mainId !== null && wanted && !opened && !error;
  useEffect(() => {
    if (!opening) return;
    let current = true;
    api.openSide(mainId, sideId).then(() => { if (current) setOpened(true); })
      .catch((reason) => { if (current) setError(messageOf(reason)); });
    return () => { current = false; };
  }, [opening, mainId, sideId]);
  /** Asking something, or changing it, starts it. */
  const wake = async () => {
    if (opened || !mainId) return;
    await api.openSide(mainId, sideId);
    setOpened(true);
  };
  const ask = async (...[commandId, prompt, attachmentIds, documentIds = [], references = [], quotes = []]:
  Parameters<typeof stream.submitTurn>) => {
    const { localFiles } = drafts.draftFor(sideId);
    await wake();
    const files = await withLocalFiles(sideId, localFiles, { attachmentIds, documentIds, quotes });
    await api.submitTurn(sideId, { command_id: commandId, prompt, references, ...files });
    return "accepted" as const;
  };
  const open = useCallback(() => { setError(""); setWanted(true); }, []);

  const finished = state?.timeline?.filter((item) => item.kind === "tool" && item.phase !== "running").length ?? 0;
  const seen = useRef(finished);
  useEffect(() => {
    const before = seen.current;
    seen.current = finished;
    if (finished > before) onFilesChanged();
  }, [finished, onFilesChanged]);

  const cancelTurn = useTurnCancel(sendCommand);
  const fail = useCallback((reason: unknown) => setError(messageOf(reason)), []);
  const patchSession = (patch: Partial<ViewState["session"]>) => setState((current) => (
    current?.session.session_id === sideId ? { ...current, session: { ...current.session, ...patch } } : current));
  const rewrite = useMessageRewrite({
    state, ensureLive: async (id) => { await wake(); return id; }, onRewound: () => setSent((count) => count + 1), fail,
  });
  const messageActions: MessageActions | undefined = state ? {
    ...rewrite,
    toMain: (text, id) => toMain((current) => withQuote(current, makeQuote("side", text, { at: `${id}:text`, nth: 1, side: sideId }))),
  } : undefined;
  return {
    state, error, sent, preview: !opened, open, messageActions, updateDraft, cancelTurn, fail,
    draft: drafts.draftFor(sideId),
    respond: stream.respondToInteraction,
    cancelQueued: stream.cancelQueued,
    submit: (...turn: Parameters<typeof stream.submitTurn>) => {
      setSent((count) => count + 1);
      setError("");
      return opened ? stream.submitTurn(...turn) : ask(...turn);
    },
    changeModel: (model: string) => {
      wake().then(() => api.setModel(sideId, model))
        .then((changed) => patchSession({ ...modelFields(changed), model })).catch(fail);
    },
    changeEffort: (effort: ReasoningEffort) => {
      wake().then(() => api.setEffort(sideId, effort))
        .then(({ reasoning_effort }) => patchSession({ reasoning_effort })).catch(fail);
    },
  };
}

export type SideChat = ReturnType<typeof useSideChat>;
