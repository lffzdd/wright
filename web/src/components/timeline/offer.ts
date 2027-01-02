import { createContext } from "react";
import type { BlockMark, TimelineItem, ViewState } from "../../types";

/** What a suggested block in the conversation can do. */
export type OfferActions = {
  /** The call of the suggestion that is still open: nothing was asked since. */
  open?: string;
  /** A turn runs. What is put on now would only be there after it. */
  running: boolean;
  /** The work the conversation runs as. */
  work?: string;
  /** Opens a conversation that is only shown; returns the id to work with. */
  wake?: (sessionId: string) => Promise<string>;
  /** By call: which of the suggested blocks the conversation went on with. None for one that is not decided. */
  answers?: Map<string, string[]>;
  /** Opens what a block is. Missing where its details cannot be had. */
  show?: (id: string) => void;
};
export const OfferContext = createContext<OfferActions>({ running: false });

export function openOffer(state: Pick<ViewState, "timeline" | "active_turn">): string | undefined {
  const now = state.active_turn?.tools.filter((tool) => tool.name === "suggest_blocks" && !decidedBlocks(tool.data)).at(-1);
  if (now) return now.call_id;
  const items = state.timeline ?? [];
  const asked = items.reduce((last, item, index) => item.role === "user" ? index : last, -1);
  return items.slice(asked + 1).filter((item) => (
    item.name === "suggest_blocks" && !decidedBlocks(item.result?.data))).at(-1)?.call_id;
}

/** The blocks the person added when the agent waited for them, or null when it did not wait. */
export function decidedBlocks(data: unknown): string[] | null {
  const added = data && typeof data === "object" ? (data as { added?: unknown }).added : undefined;
  return Array.isArray(added) ? added.filter((id): id is string => typeof id === "string") : null;
}

/** What the person said when they did not want it. */
export function decidedWords(data: unknown): string {
  const answer = data && typeof data === "object" ? (data as { answer?: unknown }).answer : undefined;
  return typeof answer === "string" ? answer : "";
}

/** The blocks a call names, or null when it is not a suggestion. */
export function suggestedBlocks(name: string | undefined, args: Record<string, unknown> | undefined): string[] | null {
  if (name !== "suggest_blocks" || !Array.isArray(args?.blocks)) return null;
  return [...new Set(args.blocks.filter((id): id is string => typeof id === "string"))];
}

/**
 * What became of each suggestion, and by the id of the message: the blocks that it took from a suggestion,
 * and what else was changed before it.
 * Read off what the messages say, so it stays as it was when the blocks change again.
 */
export function blockHistory(timeline: TimelineItem[]) {
  const answers = new Map<string, string[]>();
  const taken = new Map<string, string[]>();
  const changes = new Map<string, BlockMark>();
  let on: string[] | undefined;
  let open = new Map<string, string[]>();
  for (const item of timeline) {
    const ids = item.phase === "failed" ? null : suggestedBlocks(item.name, item.arguments);
    if (ids && item.call_id && !decidedBlocks(item.result?.data)) open.set(item.call_id, ids);
    if (item.kind !== "text" || item.role !== "user" || item.interjection) continue;
    on = item.blocks?.on ?? on;
    const suggested = new Set<string>();
    for (const [call, asked] of on ? open : []) {
      const added = asked.filter((id) => on?.includes(id));
      answers.set(call, added);
      added.forEach((id) => suggested.add(id));
    }
    open = new Map();
    const { blocks } = item;
    if (blocks?.said && suggested.size) taken.set(item.id, [...suggested]);
    const added = blocks?.added?.filter((id) => !taken.get(item.id)?.includes(id)) ?? [];
    if (blocks && (added.length || blocks.removed?.length || blocks.work_name !== undefined)) {
      changes.set(item.id, { ...blocks, added });
    }
  }
  return { answers, taken, changes };
}
