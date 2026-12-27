import type { Quote } from "./quotes";

/** The rows of a conversation that keep their id: a reply or reasoning, a tool call, a message of the person. */
const ROW = "[data-context-id], [data-call-id], [data-toc-id]";
const rowId = (row: HTMLElement) => row.dataset.contextId ?? row.dataset.callId ?? row.dataset.tocId ?? "";
/** Buttons are not text of the conversation, and neither is a message that quotes it. */
const NOT_TEXT = "button";
const HIDDEN = "[hidden], details:not([open])";

/**
 * A selection and the page break lines differently, and a whole reply is quoted with its Markdown
 * signs, which the page does not show: none of these count.
 */
const DROPPED = /[\s*_`#>|~[\]-]/;
const compact = (text: string) => text.replace(new RegExp(DROPPED, "g"), "");
const withoutLinks = (text: string) => text.replace(/\]\([^)\s]*\)/g, "");
/** Enough to tell a passage from others; the rest of a long one may be drawn differently. */
const PROBES = [160, 60, 24];
const TAIL = 24;

type Piece = { node: Text; start: number };
type PageText = { text: string; pieces: Piece[]; /** Where the row that was asked for ends. */ rowEnd: number };

/** The text of the page from `row` on, or of the whole conversation. Reads `beyond` characters past the row. */
function readText(scope: HTMLElement, row: HTMLElement = scope, beyond = 0): PageText {
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  walker.currentNode = row;
  const pieces: Piece[] = [];
  let text = "";
  let rowEnd = 0;
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    const inside = row.contains(node);
    if (!inside && text.length > rowEnd + beyond) break;
    if (node.parentElement?.closest(NOT_TEXT)) continue;
    pieces.push({ node, start: text.length });
    text += compact(node.data);
    if (inside) rowEnd = text.length;
  }
  return { text, pieces, rowEnd };
}

/** Where in its node the character at a position of the compact text is. */
function pointAt(page: PageText, at: number): { node: Text; offset: number } | null {
  const piece = page.pieces.filter(({ start }) => start <= at).at(-1);
  if (!piece) return null;
  let left = at - piece.start;
  for (let offset = 0; offset < piece.node.data.length; offset += 1) {
    if (DROPPED.test(piece.node.data[offset])) continue;
    if (left === 0) return { node: piece.node, offset };
    left -= 1;
  }
  return null;
}

type Matches = { starts: number[]; endOf: (start: number) => number };

function startsOf(page: PageText, wanted: string): number[] {
  const starts: number[] = [];
  let at = page.text.indexOf(wanted);
  while (at >= 0 && at < page.rowEnd) {
    starts.push(at);
    at = page.text.indexOf(wanted, at + 1);
  }
  return starts;
}

/** Every place where the quoted text begins, by as much of it as the page shows. */
function matches(page: PageText, quoted: string): Matches | null {
  const wanted = [...new Set([compact(quoted), compact(withoutLinks(quoted))])].filter(Boolean);
  for (const all of wanted) {
    const starts = startsOf(page, all);
    if (starts.length) return { starts, endOf: (start) => start + all.length };
  }
  for (const all of wanted) for (const length of PROBES) {
    const starts = all.length > length ? startsOf(page, all.slice(0, length)) : [];
    if (!starts.length) continue;
    const tail = all.replace(/…$/, "").slice(-TAIL);
    return { starts, endOf: (start) => {
      const end = page.text.indexOf(tail, start);
      return end >= 0 && end - start < all.length * 1.5 ? end + tail.length : start + length;
    } };
  }
  return null;
}

/** The row with this id, of whatever kind. */
export function rowOf(scope: HTMLElement, id: string): HTMLElement | null {
  const value = id.replace(/["\\]/g, "\\$&");
  return scope.querySelector<HTMLElement>(`[data-context-id="${value}"], [data-call-id="${value}"], [data-toc-id="${value}"]`);
}

/** The quoted text on the page: the time in its row that was quoted, or the closest to it that is left. */
export function findQuoted(scope: HTMLElement, { text, nth = 1 }: Pick<Quote, "text" | "nth">, row = scope): Range | null {
  const page = readText(scope, row, text.length * 1.5);
  const found = matches(page, text);
  if (!found) return null;
  const start = found.starts[Math.min(nth, found.starts.length) - 1];
  const from = pointAt(page, start);
  const to = pointAt(page, found.endOf(start) - 1);
  if (!from || !to) return null;
  const range = document.createRange();
  range.setStart(from.node, from.offset);
  range.setEnd(to.node, to.offset + 1);
  return range;
}

type Place = Pick<Quote, "at" | "nth">;

/** The row's id, and which time the text occurs in it: as often as `upTo` says yes to where it begins. */
function placeIn(
  scope: HTMLElement, row: HTMLElement | null | undefined, quoted: string, upTo: (start: Range) => boolean,
): Place {
  const at = row && rowId(row);
  if (!at || /[\s\]]/.test(at)) return {};
  const page = readText(scope, row, quoted.length * 1.5);
  const starts = matches(page, quoted)?.starts ?? [];
  const nth = starts.filter((start) => {
    const point = pointAt(page, start);
    if (!point) return false;
    const range = document.createRange();
    range.setStart(point.node, point.offset);
    return upTo(range);
  }).length;
  return { at, nth: Math.max(1, nth) };
}

/** Where a selection stands: its row, and which time the text occurs there. */
export function placeOf(selected: Range, scope: HTMLElement, quoted: string): Place {
  const { startContainer } = selected;
  const element = startContainer instanceof Element ? startContainer : startContainer.parentElement;
  // The selection can begin with spaces, which do not count; so up to one that begins before it ends.
  const row = element?.closest<HTMLElement>(ROW);
  return placeIn(scope, row, quoted, (start) => start.compareBoundaryPoints(Range.END_TO_START, selected) < 0);
}

/** Looks a text up that does not say where it stands. Text in view is preferred to folded text. */
export function searchQuoted(scope: HTMLElement, quoted: string): Place | null {
  const page = readText(scope);
  const nodes = (matches(page, quoted)?.starts ?? []).flatMap((start) => pointAt(page, start) ?? []);
  const best = nodes.find(({ node }) => !node.parentElement?.closest(HIDDEN)) ?? nodes[0];
  if (!best) return null;
  const { node, offset } = best;
  const target = document.createRange();
  target.setStart(node, offset);
  return placeIn(scope, node.parentElement?.closest<HTMLElement>(ROW), quoted,
    (start) => start.compareBoundaryPoints(Range.START_TO_START, target) <= 0);
}

/** Whether a text, such as folded code, holds what was quoted. */
export const holdsQuoted = (text: string, quoted: string) => {
  const wanted = compact(quoted).slice(0, PROBES[1]);
  return Boolean(wanted) && compact(text).includes(wanted);
};

