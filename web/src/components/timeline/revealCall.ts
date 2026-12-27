import { createContext } from "react";
import type { Quote } from "../quote/quotes";

/**
 * Something another view asked to show: a tool call, a reply or reasoning by
 * its context item id (`<record>:text`, `<record>:reasoning`), or a message by
 * its outline id. When `contextId` is not on screen, `tocId` is the fallback.
 * `request` changes on every ask.
 */
export type RevealCall = {
  callId?: string; contextId?: string; tocId?: string;
  /** A subagent card to open instead of the tool card: `callId` is then the spawn call, to unfold its turn. */
  agentTaskId?: string;
  request: number;
  /** Text inside it to go to and mark, instead of the whole. */
  quote?: Quote;
  /** Told when it is nowhere on the page; without it the conversation says so itself. */
  onMissing?: () => void;
};

export const RevealCallContext = createContext<RevealCall | null>(null);