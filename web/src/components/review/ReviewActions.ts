import { createContext } from "react";

/** What a review in the conversation can do outside of it. */
export const ReviewActionsContext = createContext<{
  /** Opens the list of changes. */
  view?: () => void;
  /** The call of the last review. */
  latest?: string;
  /** Puts a request into the composer. */
  ask?: (text: string) => void;
}>({});
