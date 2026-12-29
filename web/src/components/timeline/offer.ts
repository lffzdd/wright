import { createContext } from "react";
import type { ViewState } from "../../types";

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
};
export const OfferContext = createContext<OfferActions>({ running: false });

export function openOffer(state: Pick<ViewState, "timeline" | "active_turn">): string | undefined {
  const now = state.active_turn?.tools.filter((tool) => tool.name === "suggest_blocks").at(-1);
  if (now) return now.call_id;
  const items = state.timeline ?? [];
  const asked = items.reduce((last, item, index) => item.role === "user" ? index : last, -1);
  return items.slice(asked + 1).filter((item) => item.name === "suggest_blocks").at(-1)?.call_id;
}
