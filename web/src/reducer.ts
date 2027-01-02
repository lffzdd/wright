import { REASONING_EFFORTS } from "./types";
import type { Attachment, BlockMark, Interaction, QueuedCommand, SessionGoal, TimelineItem, UiEvent, ViewState } from "./types";
import { quotesOf } from "./components/quote/quotes";
import { validSessionStatus } from "./protocol";
import { addNotice, ownCode } from "./reducerNotices";
import { adoptSavedIds } from "./reducerIds";
import { toolTiming } from "./reducerTiming";
import { eventOutput, knownNumber, mayChangeFiles, toolPhase, toolResult, upsertTool } from "./reducerTools";
import { applyAgent, applyAgentTask, childIdentity } from "./reducerAgents";
import { applyOwnCommand } from "./reducerOwnCommand";

function turnKey(state: ViewState, event: UiEvent): string {
  return state.active_turn?.turn_id || event.turn_id || event.event_id;
}

/** Text and reasoning share a model-step cursor and retain their timeline positions. */
function segmentId(state: ViewState, event: UiEvent, kind: "text" | "reasoning" = "text"): string {
  return `${turnKey(state, event)}:${kind === "text" ? "assistant" : "reasoning"}:${state.active_turn?.segment ?? 0}`;
}

function upsertSegment(state: ViewState, event: UiEvent, text: (previous: string) => string, kind: "text" | "reasoning" = "text"): ViewState {
  if (!state.timeline) return state;
  const id = segmentId(state, event, kind);
  const index = state.timeline.findIndex((item) => item.id === id);
  const previous = index >= 0 ? state.timeline[index].text ?? "" : "";
  const value = text(previous);
  if (index < 0 && !value) return state;
  const base = index >= 0 ? state.timeline[index] : { id, turn_id: turnKey(state, event), kind, role: "assistant" };
  // A new thought notes when it started, so its duration can be stamped once the step moves on.
  const started = index < 0 && kind === "reasoning" ? { thinking_since: event.emitted_at } : {};
  const item = { ...base, ...started, text: value };
  return {
    ...state,
    timeline: index >= 0 ? state.timeline.map((old, i) => i === index ? item : old) : [...state.timeline, item],
  };
}

/** What a resolved permission prompt amounted to, or null while it says nothing yet. */
function permissionDecision(status: string, choice: string) {
  if (status === "cancelled") return "abort";
  if (status === "denied" || choice === "deny") return "deny";
  if (status !== "approved" && !choice.startsWith("allow")) return null;
  if (choice.startsWith("allow_session")) return "session";
  return choice.startsWith("allow") && !choice.startsWith("allow_once") ? "always" : "allow";
}

/** Notes an answer on the call it was about, so the call's own card shows it. */
function stampApproval(state: ViewState, pending: Interaction | undefined, event: UiEvent): ViewState {
  const callId = pending?.kind === "permission" ? pending.call_id : undefined;
  const approval = permissionDecision(String(event.payload.status ?? ""), String(event.payload.choice ?? ""));
  if (!callId || !approval) return state;
  const stamp = <T extends { call_id?: string }>(items: T[]) => (
    items.map((item) => item.call_id === callId ? { ...item, approval } : item)
  );
  const agentId = pending?.agent_task_id;
  if (agentId) {
    return {
      ...state,
      agents: state.agents?.map((agent) => agent.task_id === agentId ? { ...agent, tools: stamp(agent.tools) } : agent),
    };
  }
  return {
    ...state,
    timeline: state.timeline && stamp(state.timeline),
    active_turn: state.active_turn && { ...state.active_turn, tools: stamp(state.active_turn.tools) },
  };
}

/** A line of its own for an answer no call in the transcript can show, such as one about a host a command reached. */
function permissionRecord(pending: Interaction | undefined, event: UiEvent): TimelineItem | null {
  if (!pending || pending.kind !== "permission") return null;
  const status = String(event.payload.status ?? "");
  const choice = String(event.payload.choice ?? "");
  const decision = permissionDecision(status, choice);
  if (!decision || decision === "deny") return null;
  return {
    id: pending.request_id,
    kind: "approval",
    phase: decision === "abort" ? "cancelled" : "approved",
    decision,
    interaction: pending,
    turn_id: event.turn_id,
  };
}

function stampTurnResult(items: TimelineItem[], turnId: string | undefined, payload: Record<string, unknown>) {
  const usage = payload.turn_usage;
  const fields: Partial<TimelineItem> = {};
  if (typeof payload.turn_elapsed_ms === "number") fields.turn_elapsed_ms = payload.turn_elapsed_ms;
  if (usage && typeof usage === "object") fields.turn_usage = usage as TimelineItem["turn_usage"];
  if (payload.turn_changes && typeof payload.turn_changes === "object") {
    fields.turn_changes = payload.turn_changes as TimelineItem["turn_changes"];
  }
  if (typeof payload.model_turns === "number") fields.model_turns = payload.model_turns;
  if (!Object.keys(fields).length) return items;
  let last = items.length - 1;
  for (let i = 0; i < items.length; i += 1) if (items[i].turn_id === turnId) last = i;
  return items.map((item, i) => i === last ? { ...item, ...fields } : item);
}

/** Stamp how long the turn's open thought ran, now that something other than thinking arrived. */
function finishThinking(state: ViewState, event: UiEvent): ViewState {
  if (!state.timeline) return state;
  const ended = Date.parse(event.emitted_at);
  if (Number.isNaN(ended)) return state;
  let changed = false;
  const timeline = state.timeline.map((item) => {
    if (item.kind !== "reasoning" || !item.thinking_since || typeof item.duration_ms === "number") return item;
    const started = Date.parse(item.thinking_since);
    if (Number.isNaN(started) || ended < started) return item;
    changed = true;
    return { ...item, duration_ms: ended - started };
  });
  return changed ? { ...state, timeline } : state;
}

function closeSegment(state: ViewState, event: UiEvent): ViewState {
  if (!state.active_turn || !state.timeline) return state;
  const open = state.timeline.some((item) => (item.id === segmentId(state, event) || item.id === segmentId(state, event, "reasoning")) && item.text);
  if (!open) return state;
  return { ...state, active_turn: { ...state.active_turn, segment: (state.active_turn.segment ?? 0) + 1, content: "", reasoning: "" } };
}

export function applyEvent(state: ViewState, event: UiEvent): ViewState {
  if (state.resync) return state;
  if (event.version !== 2) return { ...state, resync: true };
  if (event.stream_id !== state.stream_id) return { ...state, resync: true };
  if (event.session_id !== state.session.session_id) return state;
  if (event.seq <= state.last_seq) return state;
  if (event.seq !== state.last_seq + 1) return { ...state, resync: true };
  if (state.seen.includes(event.event_id)) return state;
  if (event.type === "session.status_changed" && !validSessionStatus(event.payload, event.session_id)) {
    return { ...state, resync: true };
  }
  const seen = [...state.seen.slice(-1999), event.event_id];
  const agentTask = event.type === "task.updated" && event.payload.type === "agent_task";
  const child = agentTask ? null : childIdentity(event);
  let next: ViewState = {
    ...state,
    agents: state.agents ?? [],
    queued_commands: state.queued_commands ?? [],
    seen,
    last_seq: event.seq,
    files_revision: mayChangeFiles(event) ? event.seq : state.files_revision,
    resync: false,
  };
  if (agentTask) return applyAgentTask(next, event.payload);
  if (event.type.startsWith("user_command.")) return applyOwnCommand(next, event);
  if (child && event.type !== "interaction.requested" && event.type !== "interaction.resolved") {
    return applyAgent(next, event, child);
  }
  // Anything but more thinking ends the open thought; its time comes from the events' own clocks.
  if (event.type !== "reasoning.delta") next = finishThinking(next, event);
  if (event.type === "plan.updated") {
    if (event.payload.plan && typeof event.payload.plan === "object") next.plan = event.payload.plan as ViewState["plan"];
  } else if (event.type === "turn.started") {
    next.active_turn = {
      turn_id: event.turn_id,
      run_id: typeof event.payload.run_id === "string" ? event.payload.run_id : undefined,
      started_at: event.emitted_at,
      prompt: String(event.payload.prompt ?? ""),
      attachments: Array.isArray(event.payload.attachments) ? event.payload.attachments as Attachment[] : [],
      quotes: quotesOf(event.payload.quotes),
      reasoning: "",
      content: "",
      tools: [],
      segment: 0,
    };
    // Notices belong to the turn that produced them; a new turn starts clean. One about the
    // session's opening stays for its first turn: a message can start both at once.
    next.notices = state.notices.filter((item) => item.kind === "opening").map((item) => ({ ...item, kind: "opened" }));
    next.session = { ...state.session, status: "running" };
    const turn = event.turn_id || event.event_id;
    const wake = event.payload.wake as { name?: string; text?: string } | undefined;
    if (next.timeline) next.timeline = [...next.timeline, wake
      ? { id: `${turn}:wake`, kind: "wake", turn_id: event.turn_id, name: wake.name, text: wake.text }
      : {
        id: `${turn}:user`, kind: "text", role: "user",
        turn_id: event.turn_id, text: next.active_turn.prompt, attachments: next.active_turn.attachments,
        quotes: next.active_turn.quotes, blocks: event.payload.blocks as BlockMark | undefined,
      }];
    const commandId = String(event.payload.command_id ?? "");
    next.queued_commands = next.queued_commands.filter((item) => item.command_id !== commandId);
    next.queue_depth = next.queued_commands.length;
  } else if (event.type === "turn.interjected") {
    // A message sent while the turn ran: it joins this turn after what has
    // streamed so far, and the reply continues in a new segment below it.
    const commandId = String(event.payload.command_id ?? "");
    next = closeSegment(next, event);
    if (next.timeline) next.timeline = [...next.timeline, {
      id: `${commandId || event.event_id}:interjection`, kind: "text", role: "user",
      turn_id: event.turn_id, text: String(event.payload.prompt ?? ""), interjection: true, quotes: quotesOf(event.payload.quotes),
    }];
    next.queued_commands = next.queued_commands.filter((item) => item.command_id !== commandId);
    next.queue_depth = next.queued_commands.length;
  } else if (event.type === "reasoning.delta" && next.active_turn) {
    const piece = String(event.payload.piece ?? "");
    next.active_turn = { ...next.active_turn, reasoning: next.active_turn.reasoning + piece };
    next = upsertSegment(next, event, (previous) => previous + piece, "reasoning");
  } else if (event.type === "content.delta" && next.active_turn) {
    const piece = String(event.payload.piece ?? "");
    next.active_turn = { ...next.active_turn, content: next.active_turn.content + piece };
    next = upsertSegment(next, event, (previous) => previous + piece);
  } else if (event.type === "content.final" && next.active_turn) {
    const content = String(event.payload.content ?? "");
    next.active_turn = { ...next.active_turn, content };
    next = upsertSegment(next, event, () => content);
  } else if (event.type.startsWith("tool.") && next.active_turn) {
    if (["tool.planned", "tool.awaiting_approval", "tool.running"].includes(event.type)) next = closeSegment(next, event);
    const phase = toolPhase(event);
    const active = next.active_turn as NonNullable<ViewState["active_turn"]>;
    next.active_turn = {
      ...active,
      tools: upsertTool(active.tools, { ...event.payload, ...(phase ? { phase } : {}) }),
    };
  } else if (["turn.completed", "turn.failed", "turn.cancelled"].includes(event.type)) {
    if (next.active_turn) {
      const status = event.type.slice("turn.".length);
      let fallback = "";
      if (event.type === "turn.failed") {
        fallback = `Turn failed: ${String(event.payload.error ?? event.payload.status ?? "unknown error")}`;
      } else if (event.type === "turn.cancelled") fallback = "Turn cancelled.";
      next.history = [...next.history, {
        turn_id: event.turn_id,
        run_id: String(event.payload.run_id ?? next.active_turn.run_id ?? ""),
        status,
        user: next.active_turn.prompt,
        assistant: next.active_turn.content || fallback,
        attachments: next.active_turn.attachments,
        tools: next.active_turn.tools,
      }];
    }
    const finished = next.active_turn?.content ?? "";
    const turnId = next.active_turn?.turn_id || event.turn_id;
    if (finished && next.timeline && !next.timeline.some((item) => item.kind === "text" && item.role === "assistant" && item.turn_id === turnId)) {
      next.timeline = [...next.timeline, { id: `${turnId || event.event_id}:assistant`, turn_id: turnId, kind: "text", role: "assistant", text: finished }];
    }
    if (event.type !== "turn.completed" && next.timeline) {
      // The outcome sits where the turn ended, not pinned under later turns.
      const runId = String(event.payload.run_id ?? next.active_turn?.run_id ?? "");
      const failure = event.payload.status === "interrupted" ? "interrupted" : "failed";
      const status = event.type === "turn.cancelled" ? "cancelled" : failure;
      const detail = event.type === "turn.failed" ? String(event.payload.error ?? "") : "";
      const id = `${runId || turnId || event.event_id}:status`;
      next.timeline = [...next.timeline.filter((item) => item.id !== id), { id, turn_id: turnId, run_id: runId, kind: "status", status, text: detail, ...ownCode(event.payload) }];
    }
    // Saved ids replace the live ones, so actions on these messages work at once.
    if (next.timeline) next.timeline = adoptSavedIds(next.timeline, turnId, event.payload);
    if (next.timeline) next.timeline = stampTurnResult(next.timeline, turnId, event.payload);
    next.active_turn = null;
    next.session = { ...next.session, status: "idle", agent_status: event.type.split(".")[1] };
    if (event.type !== "turn.completed" && !next.timeline) next = addNotice(next, event);
  } else if (event.type === "interaction.requested") {
    next.pending_interactions = [...next.pending_interactions, event.payload as Interaction];
  } else if (event.type === "interaction.resolved") {
    const requestId = String(event.payload.request_id ?? "");
    const pending = next.pending_interactions.find((item) => item.request_id === requestId);
    next.pending_interactions = next.pending_interactions.filter((item) => item.request_id !== requestId);
    next = stampApproval(next, pending, event);
    if (next.timeline) {
      const onCard = !pending?.agent_task_id
        && next.timeline.some((item) => item.call_id === pending?.call_id && item.approval);
      const record = onCard ? null : permissionRecord(pending, event);
      next.timeline = record
        ? [...next.timeline.filter((item) => item.id !== requestId), record]
        : next.timeline.filter((item) => item.kind !== "approval" || item.id !== requestId);
    }
  } else if (event.type === "usage.request") {
    next.usage = {
      ...next.usage,
      request_prompt_tokens: knownNumber(event.payload.prompt_tokens, next.usage.request_prompt_tokens),
      request_completion_tokens: knownNumber(event.payload.completion_tokens, next.usage.request_completion_tokens),
      request_total_tokens: knownNumber(event.payload.total_tokens, next.usage.request_total_tokens),
      context_tokens: knownNumber(event.payload.context_tokens, next.usage.context_tokens),
      context_limit: knownNumber(event.payload.context_limit, next.usage.context_limit),
    };
  } else if (event.type === "usage.task") {
    next.usage = {
      ...next.usage,
      prompt_tokens: knownNumber(event.payload.prompt_tokens, next.usage.prompt_tokens),
      completion_tokens: knownNumber(event.payload.completion_tokens, next.usage.completion_tokens),
      total_tokens: knownNumber(event.payload.total_tokens, next.usage.total_tokens),
      // Not sent by the server yet; the usage cards show them once it does.
      cache_read_tokens: knownNumber(event.payload.cache_read_tokens, next.usage.cache_read_tokens ?? null),
      cost_usd: knownNumber(event.payload.cost_usd, next.usage.cost_usd ?? null),
    };
  } else if (event.type === "command.accepted") {
    if (event.payload.command === "turn.submit" && event.payload.queued && !event.payload.duplicate) {
      const commandId = String(event.payload.command_id ?? "");
      if (!next.queued_commands.some((item) => item.command_id === commandId)) {
        const queued = {
          command_id: commandId,
          prompt: String(event.payload.prompt ?? ""),
        } as QueuedCommand;
        const attachments = Array.isArray(event.payload.attachments) ? event.payload.attachments as Attachment[] : [];
        if (attachments.length) queued.attachments = attachments;
        const quotes = quotesOf(event.payload.quotes);
        if (quotes.length) queued.quotes = quotes;
        next.queued_commands = [...next.queued_commands, queued];
      }
      next.queue_depth = next.queued_commands.length;
    } else if (event.payload.command === "turn.cancel_queued") {
      const target = String(event.payload.target_command_id ?? "");
      next.queued_commands = next.queued_commands.filter((item) => item.command_id !== target);
      next.queue_depth = next.queued_commands.length;
    } else if (event.payload.command === "turn.cancel_all") {
      next.queued_commands = [];
      next.queue_depth = 0;
    }
  } else if (event.type === "command.rejected") {
    if (event.payload.command === "turn.submit") {
      const commandId = String(event.payload.command_id ?? "");
      next.queued_commands = next.queued_commands.filter((item) => item.command_id !== commandId);
      next.queue_depth = next.queued_commands.length;
    }
    next = addNotice(next, event);
  } else if (["system.notice", "system.checkpoint_error", "task.updated"].includes(event.type)) {
    next = addNotice(next, event);
    if (event.type === "system.notice" && next.timeline) {
      const compaction = event.payload.compaction as { id?: string; text?: string } | undefined;
      if (compaction && typeof compaction.text === "string" && compaction.text) {
        const id = String(compaction.id || `${event.event_id}:compaction`);
        if (!next.timeline.some((item) => item.id === id)) {
          next.timeline = [...next.timeline, { id, kind: "compaction", text: compaction.text }];
        }
      }
    }
  } else if (event.type === "session.hooks_updated") {
    next.project_hooks = event.payload.project_hooks as ViewState["project_hooks"];
  } else if (event.type === "session.goal_updated") {
    next.session = { ...next.session, goal: event.payload.goal as SessionGoal | null };
  } else if (event.type === "session.mcp_updated") {
    if (Array.isArray(event.payload.mcp_servers)) next.mcp_servers = event.payload.mcp_servers as ViewState["mcp_servers"];
  } else if (event.type === "session.policy_updated") {
    const interaction = event.payload.interaction_mode;
    const permission = event.payload.permission_mode;
    const executionMode = event.payload.execution_mode;
    next.permissions_revision = event.seq;
    next.session = {
      ...next.session,
      ...(executionMode === "sandbox" || executionMode === "host" ? { execution_mode: executionMode } : {}),
      ...(interaction === "agent" || interaction === "plan" || interaction === "ask" ? { interaction_mode: interaction } : {}),
      ...(permission === "default" || permission === "acceptEdits" || permission === "auto" || permission === "bypass" || permission === "plan" ? { permission_mode: permission } : {}),
    };
  } else if (event.type === "session.status_changed") {
    if (event.payload.turn_signal === "model_turn_started") next = closeSegment(next, event);
    const model = event.payload.model;
    const effort = REASONING_EFFORTS.find((value) => value === event.payload.reasoning_effort);
    const execution = event.payload.execution;
    const lifecycle = event.payload.lifecycle;
    const queueReason = event.payload.queue_reason;
    const knownExecution = execution === "idle" || execution === "running" || execution === "queued" || execution === "waiting_for_input" || execution === "cancelling";
    const effectiveLifecycle = lifecycle ?? next.session.lifecycle;
    const effectiveExecution = knownExecution ? execution : next.session.execution;
    next.session = {
      ...next.session,
      ...(typeof model === "string" && model.trim() ? { model: model.trim() } : {}),
      ...(effort ? { reasoning_effort: effort } : {}),
      ...(lifecycle === "open" || lifecycle === "closing" || lifecycle === "closed" ? { lifecycle } : {}),
      ...(knownExecution ? { execution } : {}),
      ...(typeof queueReason === "string" ? {
        queue_reason: queueReason, queue_code: String(event.payload.queue_code ?? ""),
        queue_name: String(event.payload.queue_name ?? ""), queue_pid: String(event.payload.queue_pid ?? ""),
      } : {}),
      ...(lifecycle !== undefined || knownExecution ? {
        status: effectiveLifecycle === "closing" || effectiveLifecycle === "closed"
          ? effectiveLifecycle : effectiveExecution ?? next.session.status,
      } : {}),
    };
  }
  if (next.timeline && event.type.startsWith("tool.")) {
    const callId = String(event.payload.call_id ?? "");
    if (callId) {
      const index = next.timeline.findIndex((item) => item.id === callId);
      const previous: TimelineItem = index >= 0 ? next.timeline[index] : { id: callId, kind: "tool" };
      const phase = toolPhase(event) ?? previous.phase;
      const item = {
        ...previous, ...toolTiming(previous, event), phase,
        call_id: callId,
        name: String(event.payload.name ?? previous.name ?? "tool"),
        arguments: event.payload.arguments as Record<string, unknown> | undefined ?? previous.arguments,
        output: eventOutput(previous.output, event.payload),
        // Keep the same ToolResult envelope as the server snapshot.
        result: event.type === "tool.finished" ? toolResult(event.payload) : previous.result,
      };
      next.timeline = index >= 0 ? next.timeline.map((old, i) => i === index ? item : old) : [...next.timeline, item];
    }
  }
  if (next.timeline && event.type === "content.final" && !state.active_turn) {
    const text = String(event.payload.content ?? "");
    const turnId = next.active_turn?.turn_id || event.turn_id;
    const id = `${turnId || event.event_id}:assistant`;
    const item = { id, turn_id: turnId, kind: "text" as const, role: "assistant", text };
    next.timeline = next.timeline.some((old) => old.id === id)
      ? next.timeline.map((old) => old.id === id ? item : old)
      : [...next.timeline, item];
  }
  return next;
}
