import { useEffect, useState, type RefObject } from "react";
import { scrollBehavior } from "../../app/browser";
import { findQuoted, rowOf } from "../quote/findQuote";
import { markRevealed, markText, onReaderInput } from "../ui/revealMark";
import type { RevealCall } from "./revealCall";

/** How long a miss notice stays up. */
const REVEAL_MISS_MS = 3000;
/** Frames the target must stand still to count as settled, and the most a reveal spends getting there. */
const STILL_FRAMES = 5;
const REVEAL_FRAMES = 300;
/** Frames in which the target has to appear. Quoted text can be in a card whose content is still being drawn. */
const FIND_FRAMES = 3;
const FIND_TEXT_FRAMES = 30;

/** Something on the page to scroll to and mark. */
type Spot = {
  rect: () => DOMRect;
  mark: () => () => void;
  /** Scrolls what lies between it and the conversation; says whether that moved anything. */
  uncover?: () => boolean;
};

const escapeAttr = (value: string) => value.replace(/["\\]/g, "\\$&");

/** The element a reveal points at, then the turn's prompt as a fallback. */
function revealSelectors(reveal: RevealCall) {
  let exact = "";
  if (reveal.agentTaskId) exact = `[data-agent-task-id="${escapeAttr(reveal.agentTaskId)}"]`;
  else if (reveal.callId) exact = `[data-call-id="${escapeAttr(reveal.callId)}"]`;
  else if (reveal.contextId) exact = `[data-context-id="${escapeAttr(reveal.contextId)}"]`;
  const fallback = reveal.tocId ? `[data-toc-id="${escapeAttr(reveal.tocId)}"]` : "";
  return { exact, fallback };
}

/** The card inside a row; the row itself is wider than what it shows. */
function revealedCard(row: HTMLElement): HTMLElement {
  const card = row.querySelector<HTMLElement>(":scope > .msg-card") ?? row.firstElementChild;
  return card instanceof HTMLElement ? card : row;
}

const rowSpot = (row: HTMLElement): Spot => ({
  rect: () => row.getBoundingClientRect(), mark: () => markRevealed(revealedCard(row)),
});

const elementOf = (range: Range) => range.startContainer.parentElement;

/** Scrolls a code block, table or card body, which scroll by themselves, to where the text begins. */
function uncover(range: Range, scroller: HTMLElement): boolean {
  let moved = false;
  for (let box = elementOf(range); box && box !== scroller; box = box.parentElement) {
    const { overflowX, overflowY } = getComputedStyle(box);
    const text = range.getClientRects()[0];
    const view = box.getBoundingClientRect();
    if (!text) return moved;
    const before = box.scrollTop + box.scrollLeft;
    if (/auto|scroll/.test(overflowY) && (text.top < view.top || text.bottom > view.bottom)) {
      box.scrollTop += text.top - view.top - box.clientHeight / 3;
    }
    if (/auto|scroll/.test(overflowX) && (text.left < view.left || text.left > view.right - 40)) {
      box.scrollLeft += text.left - view.left - box.clientWidth / 3;
    }
    moved ||= box.scrollTop + box.scrollLeft !== before;
  }
  return moved;
}

const BLOCK = "p, li, pre, td, th, h1, h2, h3, h4, blockquote, .msg-card";

/** The quoted words; null while they are not on the page or still folded away. */
function textSpot(scroller: HTMLElement, reveal: RevealCall): Spot | null {
  const { quote } = reveal;
  if (!quote) return null;
  const find = () => {
    const row = quote.at ? rowOf(scroller, quote.at) : scroller;
    const range = row && findQuoted(scroller, quote, row);
    return range && !elementOf(range)?.closest("[hidden]") ? range : null;
  };
  let range = find();
  if (!range) return null;
  // Text that is drawn anew, as when its code gets colours, leaves the range empty.
  const current = (): Range => {
    if (range!.collapsed || !range!.startContainer.isConnected) range = find() ?? range;
    return range!;
  };
  return {
    rect: () => current().getBoundingClientRect(),
    uncover: () => uncover(current(), scroller),
    mark: () => {
      const element = elementOf(current());
      return markText(current()) ?? markRevealed(element?.closest<HTMLElement>(BLOCK) ?? element ?? scroller);
    },
  };
}

/**
 * Scrolls to what a reveal asks for and highlights it once it is in view, until the reader
 * scrolls, clicks or types. Says when it could not be found.
 */
export function useRevealCall(scroller: RefObject<HTMLDivElement | null>, reveal: RevealCall | null) {
  const [missed, setMissed] = useState(false);
  useEffect(() => {
    if (!reveal) return;
    let missTimer: number | undefined;
    let frame = 0;
    let unmark: (() => void) | undefined;
    const { exact, fallback } = revealSelectors(reveal);
    const later = (run: () => void) => { frame = window.requestAnimationFrame(run); };
    // What is around the target may still unfold or load, before and during the scroll. So go once it
    // stands still, and when the scroll has stopped, look again whether it is where it should be.
    const settle = (node: HTMLElement, spot: Spot, last: { offset: number; still: number }, frames: number) => {
      const offset = spot.rect().top - node.getBoundingClientRect().top;
      const still = Math.abs(offset - last.offset) < 0.5 ? last.still + 1 : 0;
      const next = (count: number) => later(() => settle(node, spot, { offset, still: count }, frames - 1));
      if (still < STILL_FRAMES && frames > 0) return next(still);
      if (frames > 0 && spot.uncover?.()) return next(0);
      const furthest = Math.max(0, node.scrollHeight - node.clientHeight);
      const top = Math.min(furthest, Math.max(0, offset + node.scrollTop - node.clientHeight / 3));
      if (Math.abs(top - node.scrollTop) < 2 || frames <= 0) {
        unmark = spot.mark();
        return;
      }
      if (typeof node.scrollTo === "function") node.scrollTo({ top, behavior: scrollBehavior() });
      else node.scrollTop = top;
      next(0);
    };
    const miss = () => {
      if (reveal.onMissing) return reveal.onMissing();
      setMissed(true);
      missTimer = window.setTimeout(() => setMissed(false), REVEAL_MISS_MS);
    };
    const find = (node: HTMLElement, last: boolean): Spot | null => {
      const text = textSpot(node, reveal);
      // Without its words, the row they were taken from is the best there is.
      if (text || (reveal.quote && !last)) return text;
      const row = (selector: string) => selector ? node.querySelector<HTMLElement>(selector) : null;
      if (reveal.quote) {
        const from = reveal.quote.at && rowOf(node, reveal.quote.at);
        return from ? rowSpot(from) : null;
      }
      // The exact element first; once the retries run out, the turn's prompt.
      const target = row(exact) ?? (last || !exact ? row(fallback) : null);
      return target && rowSpot(target);
    };
    // A step group opened for this reveal renders its cards a frame or two later.
    const attempt = (tries: number) => {
      const node = scroller.current;
      const spot = node && find(node, tries === 0);
      if (!spot && tries > 0) return later(() => attempt(tries - 1));
      if (!node || !spot) return miss();
      setMissed(false);
      // Same as an outline jump: leave the bottom so new output does not pull the view away.
      node.dispatchEvent(new Event("tocjump"));
      settle(node, spot, { offset: Infinity, still: 0 }, REVEAL_FRAMES);
    };
    // The reader took over: stop scrolling for them.
    const stopWaiting = onReaderInput(() => window.cancelAnimationFrame(frame));
    later(() => attempt(reveal.quote ? FIND_TEXT_FRAMES : FIND_FRAMES));
    return () => {
      stopWaiting();
      window.cancelAnimationFrame(frame);
      window.clearTimeout(missTimer);
      unmark?.();
    };
  }, [reveal, scroller]);
  return missed;
}
