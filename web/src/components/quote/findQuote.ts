import { scrollBehavior } from "../../app/browser";
import { markRevealed } from "../ui/revealMark";
import type { Quote, QuoteSource } from "./quotes";

/**
 * A selection and the page break lines differently, and a whole reply is quoted with its Markdown
 * signs, which the page does not show: none of these count.
 */
const compact = (text: string) => text.replace(/\]\([^)\s]*\)/g, "").replace(/[\s*_`#>|~[\]-]+/g, "");
/** Enough to tell a passage from others; the end of a long one may be drawn differently. */
const PROBES = [160, 60, 24];

export const quoteScope = (from: QuoteSource) => document.querySelector<HTMLElement>(`[data-quote-scope="${from}"]`);

/** The smallest element that holds the beginning of the quoted text; null when it is not on the page. */
export function findQuoted(scope: HTMLElement, quoted: string): HTMLElement | null {
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  const nodes: { node: Node; end: number }[] = [];
  let text = "";
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    // A message that quotes the text is not where it comes from.
    if (node.parentElement?.closest(".sent-quote")) continue;
    text += compact(node.nodeValue ?? "");
    nodes.push({ node, end: text.length });
  }
  const wanted = compact(quoted);
  if (!wanted) return null;
  for (const length of PROBES) {
    const at = text.indexOf(wanted.slice(0, length));
    if (at < 0) continue;
    const found = nodes.find((item) => item.end > at)?.node.parentElement;
    return found?.closest<HTMLElement>("p, li, pre, td, th, h1, h2, h3, h4, blockquote, .msg-card") ?? found ?? null;
  }
  return null;
}

/** Scrolls to the quoted text and marks it. */
export function revealQuoted({ from, text }: Quote): boolean {
  const scope = quoteScope(from);
  const target = scope && findQuoted(scope, text);
  if (!scope || !target) return false;
  // The reader goes elsewhere, so new output must not pull the view back to the end.
  scope.dispatchEvent(new Event("tocjump"));
  target.scrollIntoView({ block: "center", behavior: scrollBehavior() });
  markRevealed(target);
  return true;
}
