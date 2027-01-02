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

/** What it was told, what it did about that, and what it said in the end: one exchange of its conversation. */
export type SubagentRound = { asked: string; steps: SubagentStep[]; answer: string };

/** Its conversation in the order it was held. The latest round has what streamed in since. */
export function subagentRounds(agent: SubagentInfo, items: TimelineItem[] | null): SubagentRound[] {
  const rounds: SubagentRound[] = [{ asked: agent.task, steps: [], answer: "" }];
  for (const step of allSteps(agent, items)) {
    if (step.kind === "told") rounds.push({ asked: step.text, steps: [], answer: "" });
    else rounds.at(-1)!.steps.push(step);
  }
  for (const round of rounds) {
    const last = round.steps.at(-1);
    if (last?.kind === "text") { round.answer = last.text; round.steps.pop(); }
  }
  const latest = rounds.at(-1)!;
  latest.answer ||= subagentAnswer(agent);
  return rounds;
}

/** The steps since it was last told something. Its final answer is left out, since the card shows that on its own. */
export function listSubagentSteps(agent: SubagentInfo, items: TimelineItem[] | null): SubagentStep[] {
  const all = allSteps(agent, items);
  const answer = subagentAnswer(agent).trim();
  return all.slice(all.map((step) => step.kind).lastIndexOf("told") + 1)
    .filter((step) => step.kind !== "text" || step.text !== answer);
}

/** What the server has in order, then what streamed in since. */
function allSteps(agent: SubagentInfo, items: TimelineItem[] | null): SubagentStep[] {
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
    if (text) steps.push({ kind: "text", id: item.id, text });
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
