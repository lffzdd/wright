import { createContext, useContext, useMemo } from "react";
import type { AgentView, ToolState, ViewState } from "../../types";

/** One delegation as the transcript shows it: its summary plus what it did live. */
export type SubagentInfo = {
  task_id: string;
  /** The subagent that started this one; "" for one the session started. */
  parent_id: string;
  tool_call_id: string;
  depth: number;
  status: string;
  task: string;
  steps: number | null;
  step_budget: number | null;
  total_tokens: number | null;
  cost_usd: number | null;
  error: string;
  /** The final answer: kept with the session, so saved sessions have it too. */
  result: string;
  /** Text the child streamed in this view. */
  content: string;
  tools: ToolState[];
  /** Tool calls were streamed in this view; a saved session keeps only the summary. */
  live: boolean;
};

const numberOr = (value: unknown, fallback: number | null) => (typeof value === "number" ? value : fallback);

/**
 * Subagents by task id. The snapshot summary is the baseline; live progress
 * (status updates, streamed tools and text) wins where it has a value.
 */
export function subagentIndex(
  agents: ViewState["agents"], subagents: ViewState["subagents"],
): Map<string, SubagentInfo> {
  const index = new Map<string, SubagentInfo>();
  for (const item of subagents ?? []) {
    if (!item.task_id) continue;
    index.set(item.task_id, {
      task_id: item.task_id, parent_id: item.parent_id ?? "", tool_call_id: item.tool_call_id ?? "",
      depth: item.depth ?? 1, cost_usd: numberOr(item.cost_usd, null),
      status: item.status ?? "running", task: item.task ?? "",
      steps: numberOr(item.steps_used, null), step_budget: numberOr(item.step_budget, null),
      total_tokens: numberOr(item.total_tokens, null), error: item.error ?? "", result: item.result ?? "",
      content: "", tools: [], live: false,
    });
  }
  for (const agent of agents ?? []) index.set(agent.task_id, mergeLive(index.get(agent.task_id), agent));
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
    steps: numberOr(agent.steps, base?.steps ?? null),
    step_budget: numberOr(agent.step_budget, base?.step_budget ?? null),
    total_tokens: numberOr(agent.total_tokens, base?.total_tokens ?? null),
    cost_usd: numberOr(agent.cost_usd, base?.cost_usd ?? null),
    error: agent.error || base?.error || "",
    result: agent.result || base?.result || "",
    content: agent.content || "",
    tools: agent.tools ?? [],
    live: true,
  };
}

/** Where the subagents live: their session, the saved session's project, and whether it is open. */
export type SubagentScope = { sessionId: string; projectId?: string; open: boolean };

type SubagentView = { index: Map<string, SubagentInfo>; scope: SubagentScope | null };

export const SubagentContext = createContext<SubagentView>({ index: new Map(), scope: null });

/** The subagent index and its scope for a transcript, kept stable while neither changes. */
export function useSubagentView(state: ViewState): SubagentView {
  const { agents, subagents } = state;
  const { session_id: sessionId, active: open, project_id: project } = state.session;
  return useMemo(() => ({
    index: subagentIndex(agents, subagents),
    scope: { sessionId, projectId: open ? undefined : project, open: Boolean(open) },
  }), [agents, subagents, sessionId, open, project]);
}

export function useSubagents() {
  return useContext(SubagentContext).index;
}

export function useSubagentScope() {
  return useContext(SubagentContext).scope;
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
