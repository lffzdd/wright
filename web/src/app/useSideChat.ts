import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { revealQuoted } from "../components/quote/findQuote";
import { makeQuote, type Quote, type QuoteSource } from "../components/quote/quotes";
import { withQuote, type Draft } from "../components/composer/draft";
import type { MessageActions } from "../components/timeline/TurnBlock";
import type { ReasoningEffort, SessionSummary, ViewState } from "../types";
import type { useDrafts } from "./useDrafts";
import { useMessageRewrite } from "./useMessageRewrite";
import { useSessionStream } from "./useSessionStream";
import { useTurnCancel } from "./useTurnCancel";

/** The server makes the same id; see domain/model/session/side.py. */
export const sideSessionId = (sessionId: string) => `${sessionId}-side`;

const NO_SESSIONS: SessionSummary[] = [];
const noList = async () => NO_SESSIONS;
const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));
/** How long a jump waits for the other conversation to appear. */
const REVEAL_WAIT_MS = 2_500;
const REVEAL_EVERY_MS = 60;

/**
 * The side conversation of the open session: a session of its own, opened when its tab is first
 * shown. Also moves quotes between the two conversations.
 */
export function useSideChat({ mainId, live, drafts, toMain, showSide, showMain, onFilesChanged, onMissing }: {
  mainId: string | null;
  live: boolean;
  drafts: Pick<ReturnType<typeof useDrafts>, "draftFor" | "draftsRef" | "updateDraft">;
  /** Changes the draft of the main conversation and shows it. */
  toMain: (patch: (current: Draft) => Draft) => void;
  showSide: () => void;
  showMain: () => void;
  onFilesChanged: () => void;
  /** The quoted text is no longer on the page. */
  onMissing: () => void;
}) {
  const { updateDraft } = drafts;
  const [opened, setOpened] = useState<{ main: string; side: string } | null>(null);
  const [wanted, setWanted] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(0);
  const project = useRef<string | null>(null);
  const sideId = live && opened?.main === mainId ? opened.side : null;
  // The server closed it, for example with the main session: opened again while its tab is shown.
  const lost = useCallback(() => setOpened(null), []);
  const stream = useSessionStream({
    selected: sideId, browsing: "live", setBrowsing: lost, sessions: NO_SESSIONS, workspaceId: project,
    refreshSessions: noList, draftsRef: drafts.draftsRef, updateDraft, setFatal: setError,
  });
  const { sendCommand, setState } = stream;
  const state = sideId && stream.state?.session.session_id === sideId ? stream.state : null;
  const opening = live && mainId !== null && wanted === mainId && !sideId && !error && !clearing;
  useEffect(() => {
    if (!opening) return;
    let current = true;
    api.openSide(mainId).then(({ session_id }) => { if (current) setOpened({ main: mainId, side: session_id }); })
      .catch((reason) => { if (current) setError(messageOf(reason)); });
    return () => { current = false; };
  }, [opening, mainId]);
  const open = useCallback(() => { setError(""); setWanted(mainId); }, [mainId]);

  const finished = state?.timeline?.filter((item) => item.kind === "tool" && item.phase !== "running").length ?? 0;
  const seen = useRef({ sideId, finished });
  useEffect(() => {
    const before = seen.current;
    seen.current = { sideId, finished };
    if (before.sideId === sideId && finished > before.finished) onFilesChanged();
  }, [sideId, finished, onFilesChanged]);

  const cancelTurn = useTurnCancel(sendCommand);
  const fail = useCallback((reason: unknown) => setError(messageOf(reason)), []);
  const patchSession = (patch: Partial<ViewState["session"]>) => setState((current) => (
    current?.session.session_id === sideId ? { ...current, session: { ...current.session, ...patch } } : current));
  const rewrite = useMessageRewrite({
    state, ensureLive: async (id) => id, onRewound: () => setSent((count) => count + 1), fail,
  });
  const draftKey = mainId ? sideSessionId(mainId) : "";
  const quote = (item: Quote, target: QuoteSource) => {
    if (!mainId) return;
    const add = (current: Draft) => withQuote(current, item);
    if (target === "main") { toMain(add); return; }
    updateDraft(draftKey, add);
    showSide();
  };
  const reveal = (item: Quote) => {
    if (item.from === "side") showSide();
    else showMain();
    const until = Date.now() + REVEAL_WAIT_MS;
    const look = () => {
      if (revealQuoted(item)) return;
      if (Date.now() < until) window.setTimeout(look, REVEAL_EVERY_MS);
      else onMissing();
    };
    window.setTimeout(look);
  };
  const messageActions: MessageActions | undefined = state ? {
    ...rewrite,
    toMain: (text) => toMain((current) => withQuote(current, makeQuote("side", text))),
  } : undefined;
  return {
    state, error, sent, open, quote, reveal, messageActions, updateDraft, cancelTurn, fail,
    draft: drafts.draftFor(draftKey),
    respond: stream.respondToInteraction,
    cancelQueued: stream.cancelQueued,
    submit: (...turn: Parameters<typeof stream.submitTurn>) => {
      setSent((count) => count + 1);
      setError("");
      return stream.submitTurn(...turn);
    },
    changeModel: (model: string) => {
      if (!sideId) return;
      api.setModel(sideId, model).then(({ takes_effort }) => patchSession({ model, takes_effort })).catch(fail);
    },
    changeEffort: (effort: ReasoningEffort) => {
      if (!sideId) return;
      api.setEffort(sideId, effort).then(({ reasoning_effort }) => patchSession({ reasoning_effort })).catch(fail);
    },
    /** Forgets what was said and starts an empty one. */
    clear: () => {
      if (!mainId) return;
      setOpened(null);
      setClearing(true);
      api.deleteSide(mainId).then(open).catch(fail).finally(() => setClearing(false));
    },
  };
}

export type SideChat = ReturnType<typeof useSideChat>;
