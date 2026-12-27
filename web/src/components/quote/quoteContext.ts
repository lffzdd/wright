import { createContext, useContext, useEffect, useState, type RefObject } from "react";
import type { RevealCall } from "../timeline/revealCall";
import { rowOf, searchQuoted } from "./findQuote";
import type { Quote, QuoteSource } from "./quotes";

/** Goes to where a quoted text stands. Null where there is no conversation to go to. */
export const RevealQuoteContext = createContext<((quote: Quote) => void) | null>(null);

/** The quote someone clicked; a new object, with a new `request`, for every click. */
export type QuoteTarget = { quote: Quote; request: number; onMissing: () => void };
export const QuoteTargetContext = createContext<QuoteTarget | null>(null);

/** Clicks that were followed: a conversation that is shown again later does not jump once more. */
const followed = new WeakSet<QuoteTarget>();

/** The row to go to. Its id can be of any kind, so all are asked for. */
function asReveal(scope: HTMLElement, { quote, request, onMissing }: QuoteTarget): RevealCall {
  const known = quote.at && rowOf(scope, quote.at) ? quote : null;
  const place = known ?? searchQuoted(scope, quote.text) ?? {};
  const { at } = place;
  return { callId: at, contextId: at, tocId: at, request, quote: { ...quote, at, nth: place.nth }, onMissing };
}

/** What a conversation goes to: a quote of it that was clicked, or what another view asked for since. */
export function useQuoteReveal(
  scroller: RefObject<HTMLElement | null>, scope: QuoteSource | undefined, sessionId: string, asked: RevealCall | null,
): RevealCall | null {
  const target = useContext(QuoteTargetContext);
  const [clicked, setClicked] = useState<{ reveal: RevealCall; insteadOf: RevealCall | null } | null>(null);
  useEffect(() => {
    if (!target || target.quote.from !== scope || !scroller.current || followed.has(target)) return;
    if (target.quote.side && target.quote.side !== sessionId) return;
    followed.add(target);
    setClicked({ reveal: asReveal(scroller.current, target), insteadOf: asked });
  }, [target, scope, sessionId, scroller, asked]);
  return clicked && clicked.insteadOf === asked ? clicked.reveal : asked;
}
