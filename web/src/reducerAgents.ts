import type { AgentView, UiEvent, ViewState } from "./types";
import { knownNumber, toolPhase, upsertTool } from "./reducerTools";

export function childIdentity(event: UiEvent): { taskId: string; depth: number } | null {
  const taskId = String(event.payload.agent_task_id ?? "");
  const depth = Number(event.payload.agent_depth ?? 0);
  if (depth > 0 || taskId) return { taskId: taskId || "child", depth: depth || 1 };
  return null;
}

export function applyAgent(state: ViewState, event: UiEvent, identity: { taskId: string; depth: number }): ViewState {
  const agents = [...(state.agents ?? [])];
  const index = agents.findIndex((agent) => agent.task_id === identity.taskId);
  const current: AgentView = index >= 0
    ? agents[index]
    : { task_id: identity.taskId, depth: identity.depth, content: "", tools: [], status: "running" };
  let next = current;
  if (event.type === "content.delta") {
    next = { ...current, content: current.content + String(event.payload.piece ?? "") };
  } else if (event.type === "content.final") {
    // A child may answer before its task settles; status comes from the parent's lifecycle update.
    next = { ...current, content: String(event.payload.content ?? "") };
  }
  else if (event.type.startsWith("tool.")) {
    const phase = toolPhase(event);
    // What it said before a new call belongs above that call, not under everything that follows.
    const callId = String(event.payload.call_id ?? "");
    const said = current.content.trim() && !current.tools.some((tool) => tool.call_id === callId);
    const notes = said ? [...(current.notes ?? []), { before: callId, text: current.content.trim() }] : current.notes;
    next = { ...current, notes, content: said ? "" : current.content, tools: upsertTool(current.tools, { ...event.payload, ...(phase ? { phase } : {}) }) };
  } else if (event.type === "usage.request") {
    next = {
      ...current,
      request_usage: {
        prompt_tokens: knownNumber(event.payload.prompt_tokens, current.request_usage?.prompt_tokens ?? null),
        completion_tokens: knownNumber(
          event.payload.completion_tokens, current.request_usage?.completion_tokens ?? null,
        ),
        total_tokens: knownNumber(event.payload.total_tokens, current.request_usage?.total_tokens ?? null),
      },
    };
  }
  const updated = index >= 0 ? agents.map((agent, i) => (i === index ? next : agent)) : [...agents, next];
  return { ...state, agents: updated };
}

/** The parent's report on a delegation: started, then how it ended. */
export function applyAgentTask(state: ViewState, payload: Record<string, unknown>): ViewState {
  const taskId = String(payload.task_id ?? "");
  if (!taskId) return state;
  const count = (value: unknown) => (typeof value === "number" ? value : null);
  const fields = {
    status: String(payload.status ?? "running"),
    task: String(payload.task ?? ""),
    title: String(payload.title ?? ""),
    tool_call_id: String(payload.tool_call_id ?? ""),
    steps: count(payload.steps),
    step_budget: count(payload.step_budget),
    started_at: count(payload.started_at),
    ended_at: count(payload.ended_at),
    total_tokens: count(payload.usage),
    prompt_tokens: count(payload.prompt_tokens),
    cache_read_tokens: count(payload.cache_read_tokens),
    error: String(payload.error ?? ""),
    error_code: String(payload.error_code ?? ""),
    error_params: (payload.error_params ?? {}) as Record<string, string>,
    result: String(payload.result ?? ""),
    parent_id: typeof payload.parent_id === "string" ? payload.parent_id : "",
    cost_usd: count(payload.cost_usd),
    rounds: count(payload.rounds) ?? 1,
    agent: String(payload.agent ?? ""),
    worktree: String(payload.worktree ?? ""),
    changed_files: (payload.changed_files ?? []) as string[],
  };
  const agents = state.agents ?? [];
  const found = agents.some((agent) => agent.task_id === taskId);
  const depth = Number(payload.depth ?? 1) || 1;
  // What it changed in a directory of its own is in the project now.
  const merged = !fields.worktree && [...agents, ...(state.subagents ?? [])]
    .some((agent) => agent.task_id === taskId && agent.worktree);
  const nextAgents = found
    ? agents.map((agent) => (agent.task_id === taskId ? { ...agent, ...fields } : agent))
    : [...agents, { task_id: taskId, depth, content: "", tools: [], ...fields }];
  const summary = {
    task_id: taskId, parent_id: fields.parent_id || null, tool_call_id: fields.tool_call_id,
    depth, status: fields.status, task: fields.task, title: fields.title, agent: fields.agent,
    steps_used: fields.steps ?? 0,
    step_budget: fields.step_budget ?? 0, total_tokens: fields.total_tokens, error: fields.error,
    error_code: fields.error_code, error_params: fields.error_params,
    prompt_tokens: fields.prompt_tokens, cache_read_tokens: fields.cache_read_tokens,
    result: fields.result, cost_usd: fields.cost_usd, started_at: fields.started_at, ended_at: fields.ended_at,
    rounds: fields.rounds, worktree: fields.worktree, changed_files: fields.changed_files,
  };
  const subagents = state.subagents ?? [];
  const listed = subagents.some((item) => item.task_id === taskId);
  return {
    ...state,
    ...(merged ? { files_revision: state.last_seq } : {}),
    agents: nextAgents,
    subagents: listed ? subagents.map((item) => (item.task_id === taskId ? { ...item, ...summary } : item))
      : [...subagents, summary],
  };
}
