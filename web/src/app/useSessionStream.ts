import { useCallback, useEffect, useEffectEvent, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from "react";
import { api, ApiError } from "../api";
import { transport, type Socket } from "../transport";
import { parseEvent } from "../protocol";
import { t } from "../i18n";
import { applyEvent } from "../reducer";
import type { FileReference, SessionSummary, Snapshot, ViewState } from "../types";
import { signedOutText } from "./signedOut";
import { emptyDraft, type Draft } from "../components/composer/draft";
import type { Quote } from "../components/quote/quotes";

type StreamEvent = Parameters<typeof applyEvent>[1];

export type Browsing = "draft" | "preview" | "live";
export type CommandOutcome = "accepted" | "rejected" | "unknown";

/** The server no longer has this session open; its checkpoint remains. */
function sessionGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** How many of the last events are kept to go on from a session read again. */
const RECENT_EVENTS = 2_000;

/** A stream that stayed up this long was working, so the next drop starts over with short waits. */
const STEADY_MS = 5_000;

const initialView = (snapshot: Snapshot): ViewState => ({
  ...snapshot,
  agents: snapshot.agents ?? [],
  notices: snapshot.notices ?? [],
  queued_commands: snapshot.queued_commands ?? [],
  queue_depth: (snapshot.queued_commands ?? []).length,
  seen: [],
  connection: "connecting",
  resync: false,
});

/** The session as read again, with what came meanwhile: nothing may follow to show that it is missing. */
function caughtUp(snapshot: Snapshot, recent: unknown[]): ViewState {
  const expected = { sessionId: snapshot.session.session_id, streamId: snapshot.stream_id };
  let view: ViewState = { ...initialView(snapshot), connection: "connected" };
  for (const body of recent) {
    const parsed = parseEvent(body, expected);
    if (parsed.ok) view = applyEvent(view, parsed.event);
  }
  return view;
}

/**
 * The open session's view: a live event stream for running sessions, a
 * read-only preview for saved ones. `epoch` changes whenever the view is
 * replaced, so async work started for an older view can tell it is stale.
 */
export function useSessionStream({
  selected, browsing, setBrowsing, sessions, workspaceId, refreshSessions, draftsRef, updateDraft, setFatal,
}: {
  selected: string | null;
  browsing: Browsing;
  setBrowsing: Dispatch<SetStateAction<Browsing>>;
  sessions: SessionSummary[];
  workspaceId: MutableRefObject<string | null>;
  refreshSessions: () => Promise<SessionSummary[]>;
  draftsRef: MutableRefObject<Record<string, Draft>>;
  updateDraft: (sessionId: string, patch: (current: Draft) => Draft) => void;
  setFatal: (message: string) => void;
}) {
  const [state, setState] = useState<ViewState | null>(null);
  const stateRef = useRef<ViewState | null>(null);
  stateRef.current = state;
  const socket = useRef<Socket | null>(null);
  const commandWaiters = useRef(new Map<string, (outcome: CommandOutcome) => void>());
  const epoch = useRef(0);
  const streamId = useRef("");
  const recent = useRef<unknown[]>([]);
  // Counts the times it was read again and a gap was still left.
  const [stillBehind, setStillBehind] = useState(0);
  const pendingResponses = useRef(new Map<string, Promise<boolean>>());
  const respondIds = useRef(new Map<string, string>());
  const activeSent = useRef(new Set<string>());

  // The event stream carries text and tool progress; derived inspector data
  // (context categories, accessed files, subagents) lives in the snapshot, and so does a
  // message whose turn waits for another session to leave the directory.
  const hasState = state !== null;
  const lastSeq = state?.last_seq;
  const resync = state?.resync;
  useEffect(() => {
    if (!selected || browsing !== "live" || !hasState || resync) return;
    const sessionId = selected;
    const generation = epoch.current;
    const timer = window.setTimeout(() => {
      api.sessionPanels(sessionId).then((snapshot) => {
        if (epoch.current !== generation) return;
        setState((current) => current?.session.session_id === sessionId && snapshot.last_seq >= current.last_seq ? {
          ...current,
          plan: snapshot.plan,
          context_breakdown: snapshot.context_breakdown,
          accessed_files: snapshot.accessed_files,
          subagents: snapshot.subagents,
          background_tasks: snapshot.background_tasks,
          queued_commands: snapshot.queued_commands ?? [],
          queue_depth: snapshot.queued_commands?.length ?? 0,
        } : current);
      }).catch(() => undefined);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [selected, browsing, hasState, lastSeq, resync]);

  useEffect(() => {
    if (!selected || browsing !== "live") {
      if (!selected) setState(null);
      return;
    }
    const generation = ++epoch.current;
    const sessionId = selected;
    socket.current?.close();
    let retryTimer: number | undefined;
    let pendingDeltas: StreamEvent[] = [];
    let flushFrame: number | null = null;
    const clearPendingDeltas = () => {
      if (flushFrame !== null) {
        cancelAnimationFrame(flushFrame);
        flushFrame = null;
      }
      pendingDeltas = [];
    };
    const owned = () => epoch.current === generation;
    // The server no longer knows this page, usually because it was restarted. Said once, until it is back.
    let signedOut = false;
    const reportSignedOut = (error: unknown) => {
      if (signedOut || !(error instanceof ApiError) || error.status !== 401) return;
      signedOut = true;
      setFatal(signedOutText());
    };
    const connect = (snapshot: Snapshot, attempt = 0) => {
      if (!owned()) return;
      streamId.current = snapshot.stream_id;
      recent.current = [];
      const sentHere = new Set<string>();
      let openedAt = 0;
      activeSent.current = sentHere;
      const ws = transport().open(
        `/api/v1/sessions/${sessionId}/stream?stream_id=${snapshot.stream_id}&last_seq=${snapshot.last_seq}`);
      socket.current = ws;
      const flushDeltas = (tailEvent?: StreamEvent) => {
        if (flushFrame !== null) {
          cancelAnimationFrame(flushFrame);
          flushFrame = null;
        }
        const batch = pendingDeltas;
        pendingDeltas = [];
        if (batch.length === 0 && !tailEvent) return;
        setState((current) => {
          if (!current || current.session.session_id !== sessionId) return current;
          let next = current;
          for (const queued of batch) next = applyEvent(next, queued);
          return tailEvent ? applyEvent(next, tailEvent) : next;
        });
      };
      ws.onopen = () => {
        if (!owned()) { ws.close(); return; }
        openedAt = Date.now();
        if (signedOut) {
          signedOut = false;
          setFatal("");
        }
        setState((current) => current && current.session.session_id === sessionId ? { ...current, connection: "connected" } : current);
        const pending = draftsRef.current[sessionId];
        if (pending?.commandId && (pending.phase === "awaiting" || pending.phase === "unknown")) {
          api.commandStatus(sessionId, pending.commandId).then((record) => {
            if (!owned()) return;
            if (record.status === "unknown") {
              updateDraft(sessionId, (item) => ({ ...item, phase: "unknown", reason: t("web.command_lost_hint") }));
            } else {
              updateDraft(sessionId, () => emptyDraft());
            }
          }).catch(() => {
            if (!owned()) return;
            updateDraft(sessionId, (item) => ({ ...item, phase: "unknown", reason: t("web.command_unknown_hint") }));
          });
        }
      };
      ws.onclose = () => {
        flushDeltas();
        for (const id of sentHere) {
          const waiter = commandWaiters.current.get(id);
          if (waiter) {
            commandWaiters.current.delete(id);
            waiter("unknown");
          }
        }
        if (!owned()) return;
        setState((current) => current && current.session.session_id === sessionId ? { ...current, connection: "reconnecting" } : current);
        const tries = openedAt && Date.now() - openedAt >= STEADY_MS ? 0 : attempt;
        retryTimer = window.setTimeout(() => {
          if (!owned()) return;
          api.snapshot(sessionId).then((fresh) => {
            if (!owned()) return;
            setState({ ...initialView(fresh), connection: "reconnecting" });
            connect(fresh, tries + 1);
          }).catch((error) => {
            if (!owned()) return;
            // The session was closed (for example to make room). Its history is
            // still on disk: show it instead of reconnecting forever.
            if (sessionGone(error)) { setBrowsing("preview"); refreshSessions().catch(() => undefined); return; }
            reportSignedOut(error);
            connect(snapshot, tries + 1);
          });
        }, Math.min(10_000, 500 * (2 ** Math.min(tries, 5))));
      };
      ws.onmessage = (message) => {
        if (!owned()) return;
        let body: unknown;
        try { body = JSON.parse(message.data); }
        catch { return; }
        if (body && typeof body === "object" && "snapshot" in (body as Record<string, unknown>)) {
          const snapshot = (body as { snapshot: Snapshot }).snapshot;
          if (snapshot.session?.session_id && snapshot.session.session_id !== sessionId) return;
          clearPendingDeltas();
          streamId.current = snapshot.stream_id;
          setState({ ...initialView(snapshot), connection: "connected" });
          refreshSessions().catch(() => undefined);
          return;
        }
        recent.current.push(body);
        if (recent.current.length > 2 * RECENT_EVENTS) recent.current = recent.current.slice(-RECENT_EVENTS);
        const parsed = parseEvent(body, { sessionId, streamId: streamId.current });
        if (!parsed.ok) {
          if (parsed.reason === "malformed" || parsed.reason === "session") return;
          setState((current) => (
            current && current.session.session_id === sessionId ? { ...current, resync: true } : current
          ));
          return;
        }
        const event = parsed.event;
        if (event.type === "command.accepted" || event.type === "command.rejected") {
          const waiter = commandWaiters.current.get(String(event.payload.command_id ?? ""));
          if (waiter) {
            commandWaiters.current.delete(String(event.payload.command_id ?? ""));
            waiter(event.type === "command.accepted" ? "accepted" : "rejected");
          }
        }
        if (event.type === "content.delta" || event.type === "reasoning.delta") {
          pendingDeltas.push(event);
          if (flushFrame === null) {
            flushFrame = requestAnimationFrame(() => {
              flushFrame = null;
              flushDeltas();
            });
          }
        } else {
          flushDeltas(event);
        }
        if ([
          "turn.started", "turn.completed", "turn.failed", "turn.cancelled",
          "interaction.requested", "interaction.resolved", "session.status_changed", "session.policy_updated",
        ].includes(event.type)) {
          refreshSessions().catch(() => undefined);
        }
      };
    };
    api.snapshot(sessionId).then((snapshot) => {
      if (!owned()) return;
      streamId.current = snapshot.stream_id;
      setState(initialView(snapshot));
      connect(snapshot);
    }).catch((error) => {
      if (!owned()) return;
      if (sessionGone(error)) { setBrowsing("preview"); refreshSessions().catch(() => undefined); return; }
      setFatal(String(error));
    });
    return () => {
      epoch.current += 1;
      clearPendingDeltas();
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      socket.current?.close();
    };
  }, [selected, browsing, refreshSessions, updateDraft, draftsRef, setBrowsing, setFatal]);

  // Read at load time only: the list refreshes every few seconds and must not reload the preview.
  const previewOwner = useEffectEvent((sessionId: string) =>
    sessions.find((item) => item.session_id === sessionId)?.project_id || workspaceId.current || undefined);
  useEffect(() => {
    if (browsing !== "preview" || !selected) return;
    const generation = ++epoch.current;
    const sessionId = selected;
    socket.current?.close();
    api.preview(sessionId, previewOwner(sessionId)).then((preview) => {
      if (epoch.current !== generation) return;
      const body = preview as unknown as { session: Snapshot["session"]; history?: Snapshot["history"]; timeline?: Snapshot["timeline"]; plan?: Snapshot["plan"]; subagents?: Snapshot["subagents"]; accessed_files?: Snapshot["accessed_files"]; context_breakdown?: Snapshot["context_breakdown"] };
      setState({
        ...initialView({
          stream_id: "preview",
          last_seq: 0,
          session: { ...body.session, active: false },
          history: body.history ?? [],
          timeline: body.timeline ?? [],
          active_turn: null,
          plan: body.plan ?? {},
          pending_interactions: [],
          notices: [],
          queued_commands: [],
          queue_depth: 0,
          usage: {
            prompt_tokens: null, completion_tokens: null, total_tokens: null,
            request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
            context_tokens: null, context_limit: null,
          },
          context_breakdown: body.context_breakdown ?? undefined,
          subagents: body.subagents,
          accessed_files: body.accessed_files,
        }),
        connection: "connected",
      });
    }).catch((error) => { if (epoch.current === generation) setFatal(String(error)); });
    return () => { epoch.current += 1; };
  }, [browsing, selected, setFatal]);

  useEffect(() => {
    if (!resync || !selected) return;
    const generation = epoch.current;
    const sessionId = selected;
    api.snapshot(sessionId).then((snapshot) => {
      if (epoch.current !== generation) return;
      streamId.current = snapshot.stream_id;
      const view = caughtUp(snapshot, recent.current);
      setState(view);
      if (view.resync) setStillBehind((times) => times + 1);
    }).catch((error) => {
      if (epoch.current !== generation) return;
      if (sessionGone(error)) { setBrowsing("preview"); return; }
      setFatal(String(error));
    });
  }, [resync, stillBehind, selected, setBrowsing, setFatal]);

  const sendCommand = useCallback((payload: Record<string, unknown>) => {
    const id = String(payload.command_id ?? "");
    if (socket.current?.readyState !== WebSocket.OPEN) return Promise.resolve("unknown" as const);
    activeSent.current.add(id);
    return new Promise<CommandOutcome>((resolve) => {
      commandWaiters.current.set(id, resolve);
      socket.current?.send(JSON.stringify(payload));
    });
  }, []);

  const submitTurn = useCallback((
    commandId: string, prompt: string, attachmentIds: string[], documentIds: string[] = [],
    references: FileReference[] = [], quotes: Quote[] = [],
  ) => sendCommand({
    type: "turn.submit", command_id: commandId, prompt, attachment_ids: attachmentIds, document_ids: documentIds,
    references, quotes,
  }), [sendCommand]);

  /** Takes a message that waits out of the queue. */
  const cancelQueued = useCallback((target: string) => {
    sendCommand({ type: "turn.cancel_queued", command_id: crypto.randomUUID(), target_command_id: target })
      .catch(() => undefined);
  }, [sendCommand]);

  /** Answers an approval or question; a retry reuses the first command id. */
  const respondToInteraction = useCallback((requestId: string, answer: unknown) => {
    const pending = pendingResponses.current.get(requestId);
    if (pending) return pending;
    const existing = respondIds.current.get(requestId);
    const id = existing ?? crypto.randomUUID();
    respondIds.current.set(requestId, id);
    const response = sendCommand({ type: "interaction.respond", command_id: id, request_id: requestId, answer }).then((outcome) => {
      if (outcome === "accepted" || outcome === "rejected") respondIds.current.delete(requestId);
      return outcome === "accepted";
    }).finally(() => pendingResponses.current.delete(requestId));
    pendingResponses.current.set(requestId, response);
    return response;
  }, [sendCommand]);

  return { state, setState, stateRef, epoch, sendCommand, submitTurn, cancelQueued, respondToInteraction };
}
