import { createContext } from "react";
import type { Quote } from "./quotes";

/** Goes to where a quoted text stands. Null where there is no conversation to go to. */
export const RevealQuoteContext = createContext<((quote: Quote) => void) | null>(null);
