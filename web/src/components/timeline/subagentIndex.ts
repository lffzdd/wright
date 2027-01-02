import { createContext, useContext, useMemo } from "react";
import type { AgentView, ApprovalDecision, PermissionAudit, ToolState, ViewState } from "../../types";
import { parseJsonOutput } from "../cards/StructuredOutput";
import { useStableList } from "./stable";

/** One delegation as the transcript shows it: its summary plus what it did live. */
export type SubagentInfo = {
  task_id: string;
  /** The subagent that started this one; "" for one the session started. */
  parent_id: string;
  tool_call_id: string;
  depth: number;
  status: string;
  task: string;
  /** A few words naming the job, when the model gave them; see `subagentTitle`. */
  title: string;
  /** The work or the definition it runs as; "" for an ordinary subagent. */
  agent?: string;
  steps: number | null;
  step_budget: number | null;
  /** Unix seconds; how long it ran is `subagentElapsed`. */
  started_at: number | null;
  ended_at: number | null;
  total_tokens: number | null;
  /** Input tokens, and how many of them the provider's cache served. */
  prompt_tokens: number | null;
  cache_read_tokens: number | null;
  cost_usd: number | null;
  error: string;
  /** The stable code of a common failure; "" when only `error` says what happened. */
  error_code?: string;
  error_params?: Record<string, string>;
  /** The final answer: kept with the session, so saved sessions have it too. */
  result: string;
  /** How often it was started: it can go on after it has ended. */
  rounds: number;
  /** Its own directory while it holds changes that are not merged; "" otherwise. */
  worktree: string;
  changed_files: string[];
  /** Text the child streamed in this view. */
  content: string;
  tools: ToolState[];
  /** Tool calls were streamed in this view; a saved session keeps only the summary. */
  live: boolean;
  /** Things it said before a streamed call, so they stay in order. */
  notes?: AgentView["notes"];
  /** One of its calls waits for the person's approval. */
  waiting?: boolean;
  /** As one call to it that has been followed by others: only what that call asked and got. */
  past?: boolean;
};

const numberOr = (value: unknown, fallback: number | null) => (typeof value === "number" ? value : fallback);

/**
 * Subagents by task id. The snapshot summary is the baseline; live progress
 * (status updates, streamed tools and text) wins where it has a value.
 */
export function subagentIndex(
  agents: ViewState["agents"], subagents: ViewState["subagents"],
  pending: ViewState["pending_interactions"] = [],
): Map<string, SubagentInfo> {
  const index = new Map<string, SubagentInfo>();
  for (const item of subagents ?? []) {
    if (!item.task_id) continue;
    index.set(item.task_id, {
      task_id: item.task_id, parent_id: item.parent_id ?? "", tool_call_id: item.tool_call_id ?? "",
      depth: item.depth ?? 1, cost_usd: numberOr(item.cost_usd, null),
      status: item.status ?? "running", task: item.task ?? "", title: item.title ?? "", agent: item.agent ?? "",
      started_at: numberOr(item.started_at, null), ended_at: numberOr(item.ended_at, null),
      steps: numberOr(item.steps_used, null), step_budget: numberOr(item.step_budget, null),
      total_tokens: numberOr(item.total_tokens, null), error: item.error ?? "", result: item.result ?? "",
      error_code: item.error_code ?? "", error_params: item.error_params ?? {},
      prompt_tokens: numberOr(item.prompt_tokens, null), cache_read_tokens: numberOr(item.cache_read_tokens, null),
      rounds: item.rounds ?? 1, worktree: item.worktree ?? "", changed_files: item.changed_files ?? [],
      content: "", tools: [], live: false,
    });
  }
  for (const agent of agents ?? []) index.set(agent.task_id, mergeLive(index.get(agent.task_id), agent));
  for (const interaction of pending) {
    const agent = index.get(interaction.agent_task_id ?? "");
    if (agent) agent.waiting = true;
  }
  return index;
}

function mergeLive(base: SubagentInfo | undefined, agent: AgentView): SubagentInfo {
  return {
    task_id: agent.task_id,
    parent_id: agent.parent_id || base?.parent_id || "",
    tool_call_id: agent.tool_call_id || base?.tool_call_id || "",
    depth: agent.depth || base?.depth || 1,
    status: agent.status || base?.status || "running",
    task: agent.task || base?.task || "",
    title: agent.title || base?.title || "",
    agent: agent.agent || base?.agent || "",
    steps: numberOr(agent.steps, base?.steps ?? null),
    step_budget: numberOr(agent.step_budget, base?.step_budget ?? null),
    started_at: numberOr(agent.started_at, base?.started_at ?? null),
    // One that goes on has an earlier end in its summary.
    ended_at: agent.status === "running" ? null : numberOr(agent.ended_at, base?.ended_at ?? null),
    total_tokens: numberOr(agent.total_tokens, base?.total_tokens ?? null),
    prompt_tokens: numberOr(agent.prompt_tokens, base?.prompt_tokens ?? null),
    cache_read_tokens: numberOr(agent.cache_read_tokens, base?.cache_read_tokens ?? null),
    cost_usd: numberOr(agent.cost_usd, base?.cost_usd ?? null),
    error: agent.error || base?.error || "",
    error_code: agent.error_code || base?.error_code || "",
    error_params: agent.error_code ? agent.error_params : base?.error_params,
    result: agent.result || base?.result || "",
    rounds: agent.rounds ?? base?.rounds ?? 1,
    worktree: agent.worktree ?? base?.worktree ?? "",
    changed_files: agent.changed_files ?? base?.changed_files ?? [],
    content: agent.content || "",
    tools: agent.tools ?? [],
    notes: agent.notes,
    live: true,
  };
}

const TITLE_CHARS = 72;

/**
 * What to call a subagent: the title the model gave it, or else the task's first
 * sentence without the paths that make prompts long and alike.
 */
export function subagentTitle(agent: Pick<SubagentInfo, "title" | "task" | "task_id">): string {
  if (agent.title.trim()) return agent.title.trim();
  const plain = agent.task
    .replace(/\s*\([^()]*\/[^()]*\)/g, "")
    .replace(/(^|\s)(?:\/[\w.-]+){2,}\/?/g, " ")
    .replace(/\s+/g, " ")
    .replace(/,?\s*\bin the current (?:working )?directory\b[,:]?/gi, "")
    .trim();
  const sentence = plain.split(/(?<=[.!?。！？])\s/)[0] ?? "";
  const words = sentence.replace(/[.。]$/, "");
  if (!words) return agent.task_id;
  const titled = words.charAt(0).toUpperCase() + words.slice(1);
  return titled.length > TITLE_CHARS ? `${titled.slice(0, TITLE_CHARS - 1).trimEnd()}…` : titled;
}

/** The subagent a call has go on; "" for a call that starts one. */
export function goesOn(args: Record<string, unknown> | undefined): string {
  const id = typeof args?.agent_task_id === "string" ? args.agent_task_id.trim() : "";
  return ["new", "none", "null"].includes(id) ? "" : id;
}

/** The view of a subagent that a call returned, if it has. */
export function returnedView(call: SpawnCall | undefined): Record<string, unknown> | undefined {
  const text = call?.output || (typeof call?.result?.output === "string" ? call.result.output : "");
  const parsed = (text ? parseJsonOutput(text) : call?.result) as Record<string, unknown> | null | undefined;
  return (parsed?.data ?? parsed ?? undefined) as Record<string, unknown> | undefined;
}

/** A subagent as one call to it shows it: as it is now for the latest, as it then ended for an earlier one. */
export function atCall(agent: SubagentInfo, callId: string, calls: Map<string, SpawnCall> | undefined): SubagentInfo {
  const own = [...(calls ?? [])].filter(([id, { arguments: args }]) => (
    id === agent.tool_call_id || goesOn(args) === agent.task_id));
  if (own.length < 2) return agent;
  const call = calls?.get(callId);
  const { task, title } = call?.arguments ?? {};
  const asked = {
    task: typeof task === "string" ? task : agent.task, title: typeof title === "string" ? title : agent.title,
  };
  if (own.at(-1)?.[0] === callId) return { ...agent, ...asked };
  const then = returnedView(call);
  const status = typeof then?.status === "string" && then.status !== "running" ? then.status : "completed";
  return {
    ...agent, ...asked, status, past: true, result: typeof then?.result === "string" ? then.result : "",
    error: typeof then?.error === "string" ? then.error : "", error_code: "", waiting: false, steps: null, step_budget: null,
    started_at: null, ended_at: null, content: "", tools: [], notes: undefined,
  };
}

/** Where the subagents live: their session, the saved session's project, and whether it is open. */
export type SubagentScope = { sessionId: string; projectId?: string; open: boolean };

/** The spawn_agent call behind a subagent, as it was made and as it came back. */
export type SpawnCall = {
  call_id?: string; name?: string; arguments?: Record<string, unknown>; output?: string;
  result?: Record<string, unknown> | null;
  permission_audit?: PermissionAudit; approval?: ApprovalDecision;
};

type SubagentView = {
  /** Each spawn_agent call in the transcript, by its id. */
  calls?: Map<string, SpawnCall>;
  index: Map<string, SubagentInfo>; scope: SubagentScope | null;
  /** The name the model gave each delegation, by its task: an approval carries the task but not the call. */
  taskTitles?: Map<string, string>;
};

/** Opens a subagent's details in the side panel. Null where there is no side panel. */
export const OpenSubagentContext = createContext<((taskId: string) => void) | null>(null);

function spawnTitles(calls: SpawnCall[]) {
  const titles = new Map<string, string>();
  for (const call of calls) {
    const { task, title } = call.arguments ?? {};
    if (typeof task === "string" && typeof title === "string") titles.set(task.trim(), title);
  }
  return titles;
}

export const SubagentContext = createContext<SubagentView>({ index: new Map(), scope: null });

/** The subagent index and its scope for a transcript, kept stable while neither changes. */
export function useSubagentView(state: ViewState): SubagentView {
  const { agents, subagents, pending_interactions: pending, timeline } = state;
  const tools = state.active_turn?.tools;
  const { session_id: sessionId, active: open, project_id: project } = state.session;
  // The timeline is a new array on every streamed piece; readers of this view are in every turn.
  const spawns = useStableList(useMemo(() => (
    [...(timeline ?? []), ...(tools ?? [])].filter((call: SpawnCall) => call.name === "spawn_agent")
  ), [timeline, tools]));
  return useMemo(() => {
    return {
      index: subagentIndex(agents, subagents, pending),
      calls: new Map(spawns.map((call: SpawnCall) => [call.call_id ?? "", call])),
      taskTitles: spawnTitles(spawns),
      scope: { sessionId, projectId: open ? undefined : project, open: Boolean(open) },
    };
  }, [agents, subagents, pending, spawns, sessionId, open, project]);
}

export function useSubagents() {
  return useContext(SubagentContext).index;
}

export function useSubagentScope() {
  return useContext(SubagentContext).scope;
}

/** What to call the delegation an approval asks about. */
export function useDelegationTitle(task: string): string {
  const titles = useContext(SubagentContext).taskTitles;
  return subagentTitle({ title: titles?.get(task.trim()) ?? "", task, task_id: "" });
}

/** The subagents above this one, nearest first. */
export function ancestorsOf(index: Map<string, SubagentInfo>, taskId: string): string[] {
  const chain: string[] = [];
  let parent = index.get(taskId)?.parent_id;
  while (parent && !chain.includes(parent)) {
    chain.push(parent);
    parent = index.get(parent)?.parent_id;
  }
  return chain;
}

/** The card in the conversation that shows a subagent: the outermost one's, since the rest are inside it. */
export function subagentCard(
  index: Map<string, SubagentInfo>, agent: SubagentInfo,
): { callId: string; agentTaskId: string } | undefined {
  const top = index.get(ancestorsOf(index, agent.task_id).at(-1) ?? "") ?? agent;
  return top.tool_call_id ? { callId: top.tool_call_id, agentTaskId: top.task_id } : undefined;
}
