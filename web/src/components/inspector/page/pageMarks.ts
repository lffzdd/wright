import { createContext } from "react";
import type { Quote } from "../../quote/quotes";

export type PageMarks = {
  /** The marks that go with the message being written. */
  marks: Quote[];
  /** Adds one with its picture, and with `send` sends the message at once. */
  add: (mark: Quote, picture: Blob | null, send: boolean) => Promise<void>;
};

/** Where parts of a page that the user points at go; null without a conversation. */
export const PageMarksContext = createContext<PageMarks | null>(null);
