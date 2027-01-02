import { modelFields } from "../components/composer/effort";
import { useRef, type Dispatch, type MutableRefObject, type SetStateAction } from "react";
import { api, ApiError } from "../api";
import { useT } from "../i18n";
import type { FileReference, GoalAction, ReasoningEffort, SessionSummary, ViewState } from "../types";
import type { Draft } from "../components/composer/draft";
import type { Quote } from "../components/quote/quotes";
import { sessionTitle } from "../components/session/session";
import type { MessageActions } from "../components/timeline/Timeline";
import { confirmDialog } from "../components/ui/dialogs";
import { endingSchedules } from "./endingSchedules";
import { isRun } from "./useRunOnScreen";
import type { DraftPolicy, UpdateDraft } from "./useDrafts";
import { withLocalFiles } from "./localFiles";
import { DEFAULT_WORK } from "./useWorkEditor";
import { useMessageRewrite } from "./useMessageRewrite";
import type { useSessionList } from "./useSessionList";
import type { useWorkspaces } from "./useWorkspaces";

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
    chooseDraftPolicy: (body: Partial<DraftPolicy>) => void;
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
    documentIds: string[] = [], references: FileReference[] = [], quotes: Quote[] = [],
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
          ...(current.environment === "worktree" && current.branch ? { branch: current.branch } : {}),
          execution_mode: current.execution_mode ?? "sandbox",
          client_request_id: clientRequestId,
          interaction_mode: drafts.draftPolicy.interaction_mode,
          permission_mode: drafts.draftPolicy.permission_mode,
          ...(drafts.draftPolicy.work ? { work: drafts.draftPolicy.work } : {}),
          ...(drafts.draftPolicy.blocks ? { blocks: drafts.draftPolicy.blocks, works: drafts.draftPolicy.works } : {}),
          ...(drafts.draftPolicy.model ? { model: drafts.draftPolicy.model } : {}),
        });
        sessionId = created.session.session_id;
        bind(sessionId);
        if (drafts.draftPolicy.effort) await api.setEffort(sessionId, drafts.draftPolicy.effort);
      }
      if (!sessionId) return "rejected";
      updateDraft(owner, (item) => ({ ...item, reason: tr("web.sending_message") }));
      const files = await withLocalFiles(sessionId, current.localFiles, { attachmentIds, documentIds, quotes });
      const accepted = await api.submitTurn(sessionId, { prompt, command_id: commandId, references, ...files });
      // Sent before the page knew its project: that is where the session began.
      const here = !surface || projectKey() === surface;
      if (here && epoch.current === generation) list.showSession(sessionId, true);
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
      const changed = modelFields(await api.setModel(sessionId, model));
      if (epoch.current !== generation) return;
      setState((current) => current && current.session.session_id === sessionId
        ? { ...current, session: { ...current.session, ...changed, model } }
        : current);
      refreshLater();
    } catch (error) {
      if (epoch.current === generation) setFatal(String(error));
    }
  };

  const asked = useRef(0);
  /** What the next request holds now that it is put together differently. */
  const refreshContext = async (sessionId: string) => {
    const question = ++asked.current;
    const { context_breakdown } = await api.sessionPanels(sessionId);
    if (question !== asked.current) return;
    setState((current) => current?.session.session_id === sessionId ? { ...current, context_breakdown } : current);
  };
  const putTogether = async (sessionId: string, changed: Partial<SessionSummary>) => {
    setState((current) => current?.session.session_id === sessionId
      ? { ...current, session: { ...current.session, ...changed } } : current);
    await Promise.allSettled([refreshSessions(), refreshContext(sessionId)]);
  };

  /** Goes on as another preset, from the next message on. */
  const changeWork = async (sessionId: string, work: string) => {
    await putTogether(sessionId, await api.setSessionWork(sessionId, work === DEFAULT_WORK ? "" : work));
  };

  /** Other blocks for this conversation only, from the next message on; null for those of its preset. */
  const changeBlocks = async (sessionId: string, blocks: string[] | null, works: string[]) => {
    const view = await api.setSessionBlocks(sessionId, blocks, works);
    await putTogether(sessionId, { blocks: view.own ? view.chosen : null });
    return view;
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

  const changeGoal = async (action: GoalAction) => {
    const sessionId = await resumeSelected();
    const { goal } = await api.changeGoal(sessionId, action);
    setState((now) => (now?.session.session_id === sessionId ? { ...now, session: { ...now.session, goal } } : now));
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
    const owner = session.project_id || listed(session.session_id)?.project_id || workspaceId.current || undefined;
    // Deleting works without this too, so a list that cannot be read does not stand in the way.
    const schedules = owner ? await api.projectSchedules(owner).catch(() => []) : [];
    const names = endingSchedules(schedules, session.session_id).join(tr("web.delete_session_schedules_join"));
    const ok = await confirmDialog({
      title: tr("web.delete_session_title", { label }),
      message: [tr("web.delete_session_help"), names && tr("web.delete_session_schedules", { names })].filter(Boolean).join(" "),
      confirmLabel: tr("web.delete_session"), danger: true,
    });
    if (!ok) return false;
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
  };

  /** Finds a session that may not be listed yet, refreshing the list once. A run that is only read never is. */
  const findSession = async (sessionId: string) => listed(sessionId)
    ?? (await refreshSessions()).find((item) => item.session_id === sessionId)
    ?? (isRun(sessionId)
      ? { session_id: sessionId, active: false, project_id: workspaceId.current ?? undefined } as SessionSummary
      : undefined);

  /** A history preview runs nothing; rewinding one resumes the session first, keeping its id. */
  const ensureLive = async (sessionId: string) => {
    if (browsing !== "preview") return sessionId;
    const owner = listed(sessionId)?.project_id || state?.session.project_id || projectKey();
    const liveId = await resume(sessionId, String(owner || ""));
    list.showSession(liveId, true);
    return liveId;
  };

  const fail = (error: unknown) => setFatal(String(error));
  const rewrite = useMessageRewrite({
    state, ensureLive, fail, onRewound: () => { onRewound?.(); refreshLater(); },
  });
  // A preview can rewind and fork too, unless its execution directory is gone.
  const recoverable = listed(selected)?.recoverable !== false;
  const canRewrite = browsing === "live" || (browsing === "preview" && recoverable);
  const messageActions: MessageActions | undefined = state && canRewrite ? {
    ...rewrite,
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

  /** Lets a session go on in the project checkout or in a worktree; the server opens it there. */
  const move = async (sessionId: string, environment: "local" | "worktree", carry: boolean) => {
    try {
      await api.moveSession(sessionId, environment, carry);
      list.showSession(sessionId, true);
      refreshLater();
    } catch (error) {
      fail(error);
    }
  };

  return {
    move,
    beginTurn, resumeSelected, changeModel, changeEffort, changeWork, changeBlocks, updatePolicy, startPlan, changeGoal,
    archiveSession, restoreSession,
    deleteSession, closeSession, renameSession, selectSession, findSession, messageActions,
  };
}
