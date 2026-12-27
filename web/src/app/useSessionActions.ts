import type { Dispatch, MutableRefObject, ReactNode, SetStateAction } from "react";
import { api, ApiError } from "../api";
import { useT } from "../i18n";
import type { FileReference, ReasoningEffort, SessionSummary, ViewState } from "../types";
import type { Draft } from "../components/composer/draft";
import { rewindEntries, rewindImpact, rewindNotes, sessionTitle } from "../components/session/session";
import { editMessage } from "../components/cards/messageEdit";
import type { MessageActions } from "../components/timeline/Timeline";
import { confirmDialog, type CheckOption } from "../components/ui/dialogs";
import { rewindDetailsNode } from "../components/ui/RewindDetails";
import type { DraftPolicy, UpdateDraft } from "./useDrafts";
import type { useSessionList } from "./useSessionList";
import type { useWorkspaces } from "./useWorkspaces";

type RewindDialog = { message: string; body?: ReactNode; check?: CheckOption };
type Outcome = "accepted" | "rejected" | "unknown";

/**
 * Everything the console does to sessions on the server: starting and
 * resuming them, renaming, archiving, restoring, deleting, closing, switching model and policy,
 * and rewinding or forking a conversation. Async work checks `epoch` so a
 * reply for a view that was replaced meanwhile changes nothing.
 */
export function useSessionActions({ list, workspaces, state, setState, epoch, drafts, setFatal, onRewound }: {
  list: ReturnType<typeof useSessionList>;
  workspaces: ReturnType<typeof useWorkspaces>;
  state: ViewState | null;
  setState: Dispatch<SetStateAction<ViewState | null>>;
  epoch: MutableRefObject<number>;
  drafts: {
    currentDraft: (owner: string) => Draft;
    updateDraft: UpdateDraft;
    resetDraft: (owner: string) => void;
    draftPolicy: DraftPolicy;
  };
  setFatal: (message: string) => void;
  onRewound?: () => void;
}) {
  const tr = useT();
  const { sessions, selected, browsing, refreshSessions } = list;
  const { workspaceId, launchId, projectKey } = workspaces;
  const { updateDraft } = drafts;
  const listed = (sessionId: string | null) => sessions.find((item) => item.session_id === sessionId);
  const refreshLater = () => { refreshSessions().catch(() => undefined); };

  /** Opens a saved session's runtime again; it keeps its id. */
  const resume = async (sessionId: string, owner: string) => {
    const body = { resume: sessionId, client_request_id: crypto.randomUUID() };
    const created = owner ? await api.createInWorkspace(owner, body) : await api.create(body);
    return created.session.session_id;
  };

  const beginTurn = async (
    owner: string, commandId: string, prompt: string, attachmentIds: string[],
    documentIds: string[] = [], references: FileReference[] = [],
  ): Promise<Outcome> => {
    const surface = projectKey();
    const resumeOwner = selected && browsing === "preview"
      ? listed(selected)?.project_id || state?.session.project_id || surface
      : surface;
    const generation = epoch.current;
    const current = drafts.currentDraft(owner);
    const clientRequestId = current.clientRequestId || crypto.randomUUID();
    const reason = browsing === "preview" ? tr("web.resuming_session") : tr("web.awaiting_accept");
    updateDraft(owner, (item) => ({ ...item, clientRequestId, commandId, phase: "awaiting", reason }));
    const bind = (sessionId: string) => updateDraft(owner, (item) =>
      item.clientRequestId === clientRequestId ? { ...item, boundSessionId: sessionId } : item);
    try {
      let sessionId = current.boundSessionId;
      const foreign = Boolean(resumeOwner && launchId.current && resumeOwner !== launchId.current);
      const open = (body: Record<string, unknown>) => resumeOwner && (foreign || browsing === "preview")
        ? api.createInWorkspace(resumeOwner, body)
        : api.create(body);
      if (browsing === "preview" && selected) {
        const created = await open({ resume: selected, client_request_id: clientRequestId });
        sessionId = created.session.session_id;
        bind(sessionId);
      } else if (!sessionId) {
        const created = await open({
          environment: current.environment ?? "local",
          execution_mode: current.execution_mode ?? "sandbox",
          client_request_id: clientRequestId,
          interaction_mode: drafts.draftPolicy.interaction_mode,
          permission_mode: drafts.draftPolicy.permission_mode,
          ...(drafts.draftPolicy.model ? { model: drafts.draftPolicy.model } : {}),
        });
        sessionId = created.session.session_id;
        bind(sessionId);
      }
      if (!sessionId) return "rejected";
      updateDraft(owner, (item) => ({ ...item, reason: tr("web.sending_message") }));
      const imageIds = [...attachmentIds];
      const docIds = [...documentIds];
      for (const file of current.localFiles ?? []) {
        if (file.image) {
          const record = await api.uploadAttachment(sessionId, file.file) as { id: string };
          imageIds.push(record.id);
        } else {
          const record = await api.uploadDocument(sessionId, file.file);
          docIds.push(record.id);
        }
      }
      const accepted = await api.submitTurn(sessionId, {
        prompt, command_id: commandId, attachment_ids: imageIds, document_ids: docIds, references,
      });
      if (projectKey() === surface && epoch.current === generation) list.showSession(sessionId, true);
      refreshLater();
      if (accepted && (accepted as { duplicate?: boolean }).duplicate !== true) drafts.resetDraft(owner);
      return "accepted";
    } catch (error) {
      // A 4xx answer is a definite "no" with a reason the person can act on
      // (for example: every session slot is busy). Only network failures and
      // 5xx answers leave the outcome unknown.
      const definite = error instanceof ApiError && error.status >= 400 && error.status < 500;
      const message = error instanceof Error ? error.message : String(error);
      const phase = definite ? "rejected" : "unknown";
      updateDraft(owner, (item) =>
        item.clientRequestId === clientRequestId ? { ...item, phase, reason: message } : item);
      return phase;
    }
  };

  // Viewing a saved session only reads it. Settings and the working tree need its
  // runtime, so asking for them resumes it without sending anything.
  const resumeSelected = async (): Promise<string> => {
    if (!selected) throw new Error("No session is selected");
    if (browsing === "live") return selected;
    const owner = listed(selected)?.project_id || state?.session.project_id || projectKey();
    const sessionId = await resume(selected, String(owner || ""));
    list.showSession(sessionId, true);
    refreshLater();
    return sessionId;
  };

  const changeModel = async (model: string) => {
    const sessionId = await resumeSelected().catch((error) => { setFatal(String(error)); return null; });
    const generation = epoch.current;
    if (!sessionId) return;
    try {
      const { takes_effort } = await api.setModel(sessionId, model);
      if (epoch.current !== generation) return;
      setState((current) => current && current.session.session_id === sessionId
        ? { ...current, session: { ...current.session, model, takes_effort } }
        : current);
      refreshLater();
    } catch (error) {
      if (epoch.current === generation) setFatal(String(error));
    }
  };

  const changeEffort = async (effort: ReasoningEffort) => {
    const sessionId = await resumeSelected();
    const { reasoning_effort } = await api.setEffort(sessionId, effort);
    setState((current) => current && current.session.session_id === sessionId
      ? { ...current, session: { ...current.session, reasoning_effort } }
      : current);
  };

  const updatePolicy = async (body: { interaction_mode?: string; permission_mode?: string }) => {
    const sessionId = await resumeSelected();
    await api.policy(sessionId, body);
    const interaction = body.interaction_mode;
    const permission = body.permission_mode;
    setState((current) => {
      if (!current || current.session.session_id !== sessionId) return current;
      const session: ViewState["session"] = {
        ...current.session,
        ...(interaction === "agent" || interaction === "plan" || interaction === "ask" ? { interaction_mode: interaction } : {}),
        ...(permission ? { permission_mode: permission } : {}),
      };
      return { ...current, session };
    });
  };

  const startPlan = async (permissionMode?: string) => {
    await api.startPlan(await resumeSelected(), tr("web.plan.start_message"), permissionMode);
  };

  const summaryOf = (session: { session_id: string }) => listed(session.session_id)
    ?? (state?.session.session_id === session.session_id ? state.session : session);

  const archiveSession = async (sessionId: string) => {
    const label = sessionTitle(summaryOf({ session_id: sessionId }), tr);
    const ok = await confirmDialog({
      title: tr("web.archive_title", { label }), message: tr("web.archive_help"), confirmLabel: tr("web.archive"),
    });
    if (!ok) return;
    const owner = listed(sessionId)?.project_id || state?.session.project_id || workspaceId.current || undefined;
    await api.archive(sessionId, owner);
    leaveIfShown(sessionId);
    await refreshSessions();
  };

  /** Clears the view when the session it shows has gone from the list. */
  const leaveIfShown = (sessionId: string) => {
    if (selected !== sessionId) return;
    list.remember(null);
    list.showDraft();
    setState(null);
  };

  const restoreSession = async (session: SessionSummary) => {
    await api.unarchive(session.session_id, session.project_id);
    await refreshSessions();
  };

  const deleteSession = async (session: SessionSummary) => {
    const label = sessionTitle(summaryOf(session), tr);
    const ok = await confirmDialog({
      title: tr("web.delete_session_title", { label }), message: tr("web.delete_session_help"),
      confirmLabel: tr("web.delete_session"), danger: true,
    });
    if (!ok) return false;
    const owner = session.project_id || listed(session.session_id)?.project_id || workspaceId.current || undefined;
    await api.deleteSession(session.session_id, owner);
    leaveIfShown(session.session_id);
    await refreshSessions();
    return true;
  };

  const closeSession = async (session: { session_id: string }) => {
    const sessionId = session.session_id;
    const label = sessionTitle(summaryOf(session), tr);
    const ok = await confirmDialog({
      title: tr("web.close_title", { label }), message: tr("web.close_help"), confirmLabel: tr("web.close_session"), danger: true,
    });
    if (!ok) return;
    await api.close(sessionId);
    if (selected === sessionId) {
      list.setSelected(null);
      setState(null);
    }
    await refreshSessions();
  };

  const renameSession = async (session: { session_id: string; user_goal?: string }, title: string) => {
    const next = title.trim();
    if (!next || next === sessionTitle(session, tr)) return;
    const owner = listed(session.session_id)?.project_id || workspaceId.current || undefined;
    await api.relabel(session.session_id, next, owner);
    list.relabelListed(session.session_id, next);
    setState((current) => current && current.session.session_id === session.session_id
      ? { ...current, session: { ...current.session, user_goal: next } }
      : current);
  };

  const selectSession = (session: SessionSummary) => {
    const owner = session.project_id
      || workspaces.workspaces.find((item) => item.root === session.project_root)?.project_id;
    if (owner && owner !== workspaceId.current) workspaces.selectWorkspace(owner);
    if (session.session_id !== selected) setState(null);
    list.showSession(session.session_id, Boolean(session.active));
    if (session.recoverable === false) {
      setFatal("This checkpoint can be read as history. Its execution directory is gone, so it cannot run again.");
    }
  };

  /** Finds a session that may not be listed yet, refreshing the list once. */
  const findSession = async (sessionId: string) => listed(sessionId)
    ?? (await refreshSessions()).find((item) => item.session_id === sessionId);

  /** A history preview runs nothing; rewinding one resumes the session first, keeping its id. */
  const ensureLive = async (sessionId: string) => {
    if (browsing !== "preview") return sessionId;
    const owner = listed(sessionId)?.project_id || state?.session.project_id || projectKey();
    const liveId = await resume(sessionId, String(owner || ""));
    list.showSession(liveId, true);
    return liveId;
  };

  /**
   * Asks with ``ask``, then drops the turn and sends it again. ``ask`` gets the
   * dialog text and resolves to null when dismissed; "" resends the original.
   */
  const rewind = async (
    messageId: string,
    ask: (dialog: RewindDialog, clean: boolean) => Promise<string | null>,
  ) => {
    if (!state) return;
    const impact = rewindImpact(state.timeline ?? [], messageId);
    const liveId = await ensureLive(state.session.session_id);
    const plan = await api.rewindFiles(liveId, messageId);
    const { message, restorable } = rewindNotes(impact, plan);
    const display = rewindEntries(impact, plan, tr);
    const clean = !restorable && display.blocked.length === 0 && !display.shell;
    let restore = restorable;
    const check = { label: tr("web.rewind_restore"), initial: true, onChange: (value: boolean) => { restore = value; } };
    const body = !clean ? rewindDetailsNode(display) : undefined;
    const prompt = await ask({ message, body, check: restorable ? check : undefined }, clean);
    if (prompt === null) return;
    await api.rewind(liveId, {
      message_id: messageId, command_id: crypto.randomUUID(),
      ...(prompt ? { prompt } : {}),
      ...(restore ? { files_revision: plan.revision } : {}),
    });
    onRewound?.();
    refreshLater();
  };

  const fail = (error: unknown) => setFatal(String(error));
  // A preview can rewind and fork too, unless its execution directory is gone.
  const recoverable = listed(selected)?.recoverable !== false;
  const canRewrite = browsing === "live" || (browsing === "preview" && recoverable);
  const messageActions: MessageActions | undefined = state && canRewrite ? {
    regenerate: (messageId) => {
      rewind(messageId, async (dialog) => {
        const ok = await confirmDialog({ title: tr("web.regenerate_title"), ...dialog, confirmLabel: tr("web.regenerate") });
        return ok ? "" : null;
      }).catch(fail);
    },
    retry: (messageId) => {
      rewind(messageId, async (dialog, clean) => {
        // A clean failed turn (e.g. HTTP 500 with no file/shell side-effects) retries directly without a scary confirm.
        if (clean) return "";
        const ok = await confirmDialog({ title: tr("web.retry_title"), ...dialog, confirmLabel: tr("web.retry") });
        return ok ? "" : null;
      }).catch(fail);
    },
    edit: (messageId, text) => {
      rewind(messageId, async (dialog) => {
        const edited = await editMessage({ sessionId: state.session.session_id, messageId, text, ...dialog });
        return edited === text ? "" : edited;
      }).catch(fail);
    },
    fork: (replyId) => {
      const sessionId = state.session.session_id;
      confirmDialog({ title: tr("web.fork_title"), message: tr("web.fork_help"), confirmLabel: tr("web.fork") })
        .then((ok) => {
          if (!ok) return;
          return api.fork(sessionId, replyId).then((snapshot) => {
            list.showSession(snapshot.session.session_id, true);
            refreshLater();
          });
        })
        .catch(fail);
    },
  } : undefined;

  return {
    beginTurn, resumeSelected, changeModel, changeEffort, updatePolicy, startPlan, archiveSession, restoreSession,
    deleteSession, closeSession, renameSession, selectSession, findSession, messageActions,
  };
}
