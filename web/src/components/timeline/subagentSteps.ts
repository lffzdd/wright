import type { TimelineItem, ToolState } from "../../types";
import { subagentAnswer } from "./subagentText";
import type { SubagentInfo } from "./subagentIndex";

/** One thing a subagent did: a call, from the kept record or the live stream, or something it said. */
export type SubagentStep =
  | { kind: "tool"; id: string; name: string; phase?: string; args?: Record<string, unknown>;
    item?: TimelineItem; tool?: ToolState }
  | { kind: "text"; id: string; text: string }
  /** Something it was told after it had started. */
  | { kind: "told"; id: string; text: string };

const UNFINISHED = new Set(["planned", "awaiting_approval", "running"]);
const TOOL_KINDS = new Set(["tool", "shell", "edit"]);

const fromTool = (tool: ToolState): SubagentStep => ({
  kind: "tool", id: tool.call_id, name: tool.name, phase: tool.phase, args: tool.arguments, tool,
});

function fromItem(item: TimelineItem, streamed: Map<string, ToolState>): SubagentStep {
  const id = item.call_id || item.id;
  const tool = streamed.get(id);
  // The record was read before this call ended; the stream knows how it went since.
  if (tool && UNFINISHED.has(item.phase ?? "")) return fromTool(tool);
  return { kind: "tool", id, name: item.name || item.kind, phase: item.phase, args: item.arguments, item };
}

/**
 * A subagent's steps in order: what the server has, then what streamed in since.
 * Its final answer is left out, since every view shows that on its own.
 */
export function listSubagentSteps(agent: SubagentInfo, items: TimelineItem[] | null): SubagentStep[] {
  const answer = subagentAnswer(agent).trim();
  const streamed = new Map(agent.tools.map((tool) => [tool.call_id, tool]));
  const shown = new Set<string>();
  const steps: SubagentStep[] = [];
  const task = items?.find((item) => item.kind === "text" && item.role === "user");
  for (const item of items ?? []) {
    if (item.kind === "text" && item.role === "user") {
      if (item !== task && item.text) steps.push({ kind: "told", id: item.id, text: item.text });
      continue;
    }
    if (TOOL_KINDS.has(item.kind)) {
      const step = fromItem(item, streamed);
      shown.add(step.id);
      steps.push(step);
      continue;
    }
    const text = item.kind === "text" && item.role === "assistant" ? item.text?.trim() : "";
    if (text && text !== answer) steps.push({ kind: "text", id: item.id, text });
  }
  for (const tool of agent.tools) {
    if (shown.has(tool.call_id)) continue;
    const note = agent.notes?.find((entry) => entry.before === tool.call_id);
    if (note) steps.push({ kind: "text", id: `${tool.call_id}:note`, text: note.text });
    steps.push(fromTool(tool));
  }
  // What it is writing right now, before it lands in the kept steps.
  const writing = agent.status === "running" ? agent.content.trim() : "";
  if (writing) steps.push({ kind: "text", id: "live", text: writing });
  return steps;
}
