import type { ActiveTurn, PermissionAudit, TimelineItem, ToolState } from "../../types";
import { approvalOf, refusalOf } from "../cards/PermissionRecord";
import { planRejection } from "../cards/PlanCard";
import { toolCategory, type StepCategory } from "../cards/toolKinds";
import { findingsOf } from "../review/findings";
import { decidedBlocks } from "./offer";

/** One process step of a turn: a reasoning segment or a tool call. */
export type Step = {
  key: string;
  kind: "reasoning" | "tool";
  name: string;
  toolKind?: string;
  phase?: string;
  durationMs?: number | null;
  turnId?: string;
  item?: TimelineItem;
  tool?: ToolState;
};

export type { StepCategory };

export type Segment =
  | { type: "item"; item: TimelineItem }
  | { type: "steps"; key: string; turnId?: string; steps: Step[]; standalone?: boolean };

export type StepSummary = {
  counts: Partial<Record<StepCategory, number>>;
  reasoning: number;
  failed: number;
  /** Refused, by the person or by a rule: these never ran, so they are not failures. */
  denied: number;
  running: boolean;
  durationMs: number;
};

const CATEGORY_ORDER: StepCategory[] = ["directories", "reads", "searches", "web", "browser", "commands", "background", "edits", "memory", "plans", "tools"];

export function isStepItem(item: TimelineItem): boolean {
  return item.kind === "reasoning" || item.kind === "tool" || item.kind === "shell" || item.kind === "edit";
}

export function stepFromItem(item: TimelineItem): Step {
  if (item.kind === "reasoning") return { key: item.id, kind: "reasoning", name: "", durationMs: item.duration_ms, turnId: item.turn_id, item };
  return {
    key: `tool:${item.call_id || item.id}`, kind: "tool", name: item.name || item.kind, toolKind: item.kind,
    phase: item.phase, durationMs: item.duration_ms, turnId: item.turn_id, item,
  };
}

export function stepFromTool(tool: ToolState, turnId?: string): Step {
  return { key: `tool:${tool.call_id}`, kind: "tool", name: tool.name, phase: tool.phase, turnId, tool };
}

/**
 * Replies the model wrote on its way to more work: text with a step after it in the same turn
 * (`keys` holds each item's turn), or text in the running turn when live steps follow it.
 * They read as narration between steps, not as answers of their own.
 */
export function narrationIds(
  items: TimelineItem[], keys: Array<string | undefined>, live?: { key?: string; steps: boolean },
) {
  const ids = new Set<string>();
  const stepAfter = new Set<string>();
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index];
    const key = keys[index];
    if (!key) continue;
    if (isStepItem(item)) stepAfter.add(key);
    const continues = stepAfter.has(key) || (live?.steps && key === live.key);
    if (item.kind === "text" && item.role === "assistant" && continues) ids.add(item.id);
  }
  return ids;
}

/** The call id of the last plan update that went through, so the timeline can keep just that card open. */
export function latestPlanCall(steps: Step[]): string | undefined {
  const last = [...steps].reverse()
    .find((step) => step.kind === "tool" && toolCategory(step.name, step.toolKind) === "plans" && step.phase === "succeeded");
  return last?.item ? last.item.call_id || last.item.id : last?.tool?.call_id;
}

/** A question to the person is a decision, not process noise: it never folds into a group. */
export function isQuestionStep(step: Step): boolean {
  return step.kind === "tool" && step.name === "ask_user";
}

/** The findings of a review are what the person asked for. */
const isReviewStep = (step: Step) => step.phase !== "failed"
  && findingsOf(step.item?.result?.display ?? step.tool?.display) !== null;

/** What an agent lacks, or would do otherwise from now on, is for the person to decide. */
const isOfferStep = (step: Step) => (
  ["suggest_blocks", "suggest_instructions", "suggest_preset"].includes(step.name) && step.phase !== "failed");

/**
 * Steps that stand on their own instead of folding into a group: questions
 * are decisions, and edits are the result the person came for, so their diff
 * stays in the record rather than behind a one-line summary. An edit that
 * failed changed nothing: the model tried again, so it is part of the way.
 */
export function isStandaloneStep(step: Step): boolean {
  if (isQuestionStep(step) || isReviewStep(step) || isOfferStep(step)) return true;
  if (step.kind !== "tool" || toolCategory(step.name, step.toolKind) !== "edits") return false;
  return step.phase !== "failed" || Boolean(refusalOf(step.phase, step.item?.result?.data ?? step.tool?.data));
}

/** Adds a step to the run it continues, or starts a new run. */
export function appendStep(segments: Segment[], step: Step): void {
  const last = segments[segments.length - 1];
  if (isStandaloneStep(step)) segments.push({ type: "steps", key: step.key, turnId: step.turnId, steps: [step], standalone: true });
  else if (last?.type === "steps" && !last.standalone) last.steps.push(step);
  else segments.push({ type: "steps", key: step.key, turnId: step.turnId, steps: [step] });
}

const suggestsBlocks = (segment: Segment) => {
  const step = segment.type === "steps" ? segment.steps[0] : undefined;
  return step?.name === "suggest_blocks" && !decidedBlocks(step.item?.result?.data ?? step.tool?.data);
};

/**
 * One that the turn did not wait for is called before the words on what is missing; it shows the other way round.
 * While the turn runs such a suggestion cannot be taken yet, and one that waits stands below the conversation.
 */
export function suggestionsLast(segments: Segment[], running: boolean): Segment[] {
  const suggestions = segments.filter(suggestsBlocks);
  if (!suggestions.length) return segments;
  const others = segments.filter((segment) => !suggestsBlocks(segment));
  return running ? others : [...others, ...suggestions];
}

/**
 * Splits a timeline into messages and runs of consecutive process steps.
 * Pending approvals live in the dock, so they do not split a run. A resolved
 * allow/cancel line stays in the transcript, like a question.
 */
export function segmentTimeline(items: TimelineItem[]): Segment[] {
  const segments: Segment[] = [];
  for (const item of items) {
    if (item.kind === "approval" && item.phase !== "approved" && item.phase !== "cancelled") continue;
    // A subagent's own approvals show as its steps inside its card, not in the parent's transcript.
    if (item.kind === "approval" && item.interaction?.agent_task_id) continue;
    // An allowed delegation shows as the subagent's own row; a second line would only repeat its task.
    if (item.kind === "approval" && item.phase === "approved" && item.interaction?.tool_name === "spawn_agent"
      && item.decision !== "deny") continue;
    if (!isStepItem(item)) {
      segments.push({ type: "item", item });
      continue;
    }
    appendStep(segments, stepFromItem(item));
  }
  return segments;
}

/** The timeline id of the reasoning the model is streaming right now, if any. */
export function streamingReasoningId(turn: ActiveTurn | null | undefined): string | undefined {
  if (!turn?.reasoning || turn.content) return undefined;
  return `${turn.turn_id}:reasoning:${turn.segment ?? 0}`;
}

export function stepCategory(step: Step): StepCategory | null {
  return step.kind === "reasoning" ? null : toolCategory(step.name, step.toolKind);
}

const stepCallId = (step: Step) => step.item?.call_id ?? step.item?.id ?? step.tool?.call_id ?? "";

/** `notFailed` holds the calls whose own row says they did not fail, such as a subagent someone stopped. */
export function summarizeSteps(steps: Step[], notFailed: ReadonlySet<string> = new Set()): StepSummary {
  const summary: StepSummary = { counts: {}, reasoning: 0, failed: 0, denied: 0, running: false, durationMs: 0 };
  for (const step of steps) {
    if (typeof step.durationMs === "number") summary.durationMs += step.durationMs;
    const category = stepCategory(step);
    if (!category) {
      summary.reasoning += 1;
      continue;
    }
    // An edit that failed changed no file.
    if (category !== "edits" || step.phase !== "failed") {
      summary.counts[category] = (summary.counts[category] ?? 0) + 1;
    }
    // A plan update the plan rules turned down changed nothing and is not a failure.
    const rejectedPlan = category === "plans" && planRejection(step.item?.result?.display ?? step.tool?.display);
    const audit = (step.item?.result?.permission_audit ?? step.tool?.permission_audit) as PermissionAudit | undefined;
    const refused = Boolean(refusalOf(step.phase, step.item?.result?.data ?? step.tool?.data));
    const withdrawn = approvalOf(audit, undefined, refused) === "abort";
    if (refused) summary.denied += 1;
    else if (step.phase === "failed" && !withdrawn && !rejectedPlan && !notFailed.has(stepCallId(step))) summary.failed += 1;
    if (step.phase === "planned" || step.phase === "running" || step.phase === "awaiting_approval") summary.running = true;
  }
  return summary;
}

export function summaryCategories(summary: StepSummary): Array<[StepCategory, number]> {
  return CATEGORY_ORDER
    .filter((category) => summary.counts[category])
    .map((category) => [category, summary.counts[category]!]);
}
