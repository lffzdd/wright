import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { api } from "../../api";
import { withLocalFiles } from "../../app/localFiles";
import type { useDrafts } from "../../app/useDrafts";
import { useMessageRewrite } from "../../app/useMessageRewrite";
import { useSessionStream } from "../../app/useSessionStream";
import { useTurnCancel } from "../../app/useTurnCancel";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import type { SessionSummary, ViewState, Work, WorkPatch } from "../../types";
import type { SmallChat } from "../side/SidePanel";

const NO_SESSIONS: SessionSummary[] = [];
const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));
const nothing = async () => NO_SESSIONS;

/** The conversation on the workbench. It begins with the first message and is thrown away with the page. */
export function useTryChat(
  work: Work,
  /** What is changed about it and not saved. */
  unsaved: WorkPatch | null,
  projectId: string | null, drafts: ReturnType<typeof useDrafts>,
  /** Offers to keep the question of a reply. */
  keep?: (replyId: string, state: ViewState) => void,
) {
  const { updateDraft, resetDraft } = drafts;
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(0);
  const owner = `try:${work.id}`;
  const project = useRef(projectId);
  useEffect(() => { project.current = projectId; }, [projectId]);
  const lost = useCallback(() => setSessionId(null), []);
  const stream = useSessionStream({
    selected: sessionId, browsing: "live", setBrowsing: lost, sessions: NO_SESSIONS, workspaceId: project,
    refreshSessions: nothing, draftsRef: drafts.draftsRef, updateDraft, setFatal: setError,
  });
  const state = stream.state?.session.session_id === sessionId ? stream.state : null;
  const cancelTurn = useTurnCancel(stream.sendCommand);
  const fail = useCallback((reason: unknown) => setError(messageOf(reason)), []);

  const leave = () => {
    if (!sessionId) return;
    resetDraft(sessionId);
    api.deleteSession(sessionId, projectId ?? undefined).catch(() => undefined);
  };
  const onLeave = useEffectEvent(leave);
  useEffect(() => {
    // Reloading or closing the tab does not unmount anything.
    const hidden = () => { onLeave(); setSessionId(null); };
    window.addEventListener("pagehide", hidden);
    return () => { window.removeEventListener("pagehide", hidden); onLeave(); };
  }, []);

  // A saved work is read before every message, except for its model. Of what is not saved the conversation is told.
  const known = useRef("");
  const plain = (id: string) => `${id} ${work.id} ${work.model} ${work.effort}`;
  const tell = async (id: string, values = unsaved) => {
    const said = values ? JSON.stringify([id, work.id, values]) : plain(id);
    if (known.current === said) return;
    await api.setSessionWork(id, work.id === DEFAULT_WORK && !values ? "" : work.id, values);
    known.current = said;
  };

  const begin = async (): Promise<string> => {
    if (sessionId) return sessionId;
    const body = {
      ...(work.id === DEFAULT_WORK || unsaved ? {} : { work: work.id }), client_request_id: crypto.randomUUID(),
      interaction_mode: "agent", permission_mode: drafts.draftPolicy.permission_mode, trial: true,
    };
    const { session } = await (projectId ? api.createInWorkspace(projectId, body) : api.create(body));
    if (unsaved) await tell(session.session_id);
    else known.current = plain(session.session_id);
    return session.session_id;
  };
  const submit: SmallChat["submit"] = async (commandId, prompt, attachmentIds, documentIds, references, quotes) => {
    setSent((count) => count + 1);
    setError("");
    if (sessionId) {
      await tell(sessionId);
      return stream.submitTurn(commandId, prompt, attachmentIds, documentIds, references, quotes);
    }
    const { localFiles } = drafts.draftFor(owner);
    const id = await begin();
    const given = { attachmentIds, documentIds: documentIds ?? [], quotes: quotes ?? [] };
    const files = await withLocalFiles(id, localFiles, given);
    await api.submitTurn(id, { command_id: commandId, prompt, references: references ?? [], ...files });
    resetDraft(owner);
    setSessionId(id);
    return "accepted";
  };
  const rewrite = useMessageRewrite({
    state, ensureLive: async (id) => { await tell(id); return id; },
    onRewound: () => setSent((count) => count + 1), fail,
  });
  const messageActions = state ? { ...rewrite, keep: keep && ((id: string) => keep(id, state)) } : undefined;
  const chat: SmallChat = {
    state, error, sent, preview: false, messageActions, updateDraft, cancelTurn, fail,
    draft: drafts.draftFor(sessionId ?? owner), respond: stream.respondToInteraction, cancelQueued: stream.cancelQueued,
    submit,
  };
  return {
    /** Before a message that does not come from the box below the conversation. */
    tell: async (values: WorkPatch) => { if (sessionId) await tell(sessionId, values); },
    chat, owner, started: sessionId !== null,
    restart: () => { leave(); setSessionId(null); setError(""); },
  };
}
