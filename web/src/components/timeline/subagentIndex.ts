import { createContext, useContext } from "react";
import type { AgentView, ToolState, ViewState } from "../../types";

/** One delegation as the transcript shows it: its summary plus what it did live. */
export type SubagentInfo = {
  task_id: string;
  tool_call_id: string;
  depth: number;
  status: string;
  task: string;
  steps: number | null;
  step_budget: number | null;
  total_tokens: number | null;
  error: string;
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
      task_id: item.task_id, tool_call_id: item.tool_call_id ?? "", depth: item.depth ?? 1,
      status: item.status ?? "running", task: item.task ?? "",
      steps: numberOr(item.steps_used, null), step_budget: numberOr(item.step_budget, null),
      total_tokens: numberOr(item.total_tokens, null), error: item.error ?? "",
      content: "", tools: [], live: false,
    });
  }
  for (const agent of agents ?? []) index.set(agent.task_id, mergeLive(index.get(agent.task_id), agent));
  return index;
}

function mergeLive(base: SubagentInfo | undefined, agent: AgentView): SubagentInfo {
  return {
    task_id: agent.task_id,
    tool_call_id: agent.tool_call_id || base?.tool_call_id || "",
    depth: agent.depth || base?.depth || 1,
    status: agent.status || base?.status || "running",
    task: agent.task || base?.task || "",
    steps: numberOr(agent.steps, base?.steps ?? null),
    step_budget: numberOr(agent.step_budget, base?.step_budget ?? null),
    total_tokens: numberOr(agent.total_tokens, base?.total_tokens ?? null),
    error: agent.error || base?.error || "",
    content: agent.content || "",
    tools: agent.tools ?? [],
    live: true,
  };
}

export const SubagentContext = createContext<Map<string, SubagentInfo>>(new Map());

export function useSubagents() {
  return useContext(SubagentContext);
}
