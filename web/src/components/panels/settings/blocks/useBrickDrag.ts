import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { followPointer } from "../../../ui/pointerDrag";
import type { Area, Hand, Spot } from "./layout";

/** Moving less than this is a click. */
const THRESHOLD = 5;
/** How far beside an area still counts as in it. */
const MARGIN = 10;
/** The same for the board while its blocks are arranged, as they go off beyond it. */
const BOARD_MARGIN = 16;
/** Resting this long on another block brings the two together. Moving past it does not. */
const DWELL_MS = 400;
/** The top and bottom of a block, as a share of its height, are for going before or after it. */
const EDGE = 0.25;

/** This far into a group from above or below still goes before or after it, not into it. */
const RIM = 12;

/** `spot`: where it would go; null where letting go changes nothing. */
export type Drag = Hand & { x: number; y: number; spot: Spot | null };

/** This close to the top or bottom of what scrolls, it scrolls along. */
const SCROLL_EDGE = 48;
const SCROLL_STEP = 9;
const FRAME_MS = 16;

type Point = { x: number; y: number };

function scrollerOf(element: HTMLElement | null): HTMLElement | null {
  for (let item = element; item; item = item.parentElement) {
    if (item.scrollHeight > item.clientHeight && /auto|scroll/.test(getComputedStyle(item).overflowY)) return item;
  }
  return null;
}

const holds = (element: HTMLElement) => (element.dataset.holds ?? "").split(" ");

/** How far a point is from an element; 0 inside. */
function distance(element: HTMLElement, { x, y }: Point): number {
  const box = element.getBoundingClientRect();
  return Math.hypot(Math.max(box.left - x, 0, x - box.right), Math.max(box.top - y, 0, y - box.bottom));
}

/** The first block below the pointer among these, leaving out what is in the hand. */
function nextBelow(elements: Iterable<HTMLElement>, ids: readonly string[], y: number): string | undefined {
  for (const element of elements) {
    const box = element.getBoundingClientRect();
    if (y < box.top + box.height / 2 && !ids.includes(holds(element)[0])) return holds(element)[0];
  }
  return undefined;
}

function spotIn(area: HTMLElement, ids: readonly string[], point: Point): Spot {
  const columns = Array.from(area.querySelectorAll<HTMLElement>("[data-column]"));
  const away = columns.map((column) => distance(column, point));
  const column = away.indexOf(Math.min(...away));
  const items = columns[column]?.querySelectorAll<HTMLElement>(":scope > [data-holds]") ?? [];
  return { area: area.dataset.area as Area, column, before: nextBelow(items, ids, point.y) };
}

/** The area a point belongs to. What was taken from the tray can also be put anywhere below the board. */
function areaAt(root: HTMLElement | null, hand: Hand, point: Point): HTMLElement | undefined {
  const areas = Array.from(root?.querySelectorAll<HTMLElement>("[data-area]") ?? []);
  const margin = hand.from === "board" ? BOARD_MARGIN : MARGIN;
  const found = areas.find((item) => distance(item, point) === 0)
    ?? areas.find((item) => distance(item, point) < margin);
  const tray = areas.find((item) => item.dataset.area === "tray");
  if (found || hand.from !== "tray" || !tray) return found;
  const { left, right } = tray.getBoundingClientRect();
  const under = Math.max(...areas.filter((item) => item !== tray).map((item) => item.getBoundingClientRect().bottom));
  return point.y > under && point.x > left - MARGIN && point.x < right + MARGIN ? tray : undefined;
}

/** `now`: at once, not only after a moment. */
type Partner = { id: string; before?: string; now: boolean };

/** What a single block comes together with there: a group at once, another block after a moment. */
function partnerAt({ kind, ids, from }: Hand, area: string | undefined, { x, y }: Point): Partner | null {
  if (kind === "group" || kind === "work" || (from === "board" && area === "tray")) return null;
  const under = document.elementFromPoint(x, y);
  const frame = under?.closest<HTMLElement>("[data-frame]");
  const target = frame ?? under?.closest<HTMLElement>("[data-holds]");
  const id = target && holds(target).find((other) => !ids.includes(other));
  if (!id) return null;
  if (frame) {
    const box = frame.getBoundingClientRect();
    if (y < box.top + RIM || y > box.bottom - RIM) return null;
    const before = nextBelow(frame.querySelectorAll<HTMLElement>("[data-brick]"), ids, y);
    return { id, before, now: true };
  }
  const box = target.getBoundingClientRect();
  const share = (y - box.top) / box.height;
  return share > EDGE && share < 1 - EDGE ? { id, now: false } : null;
}

/**
 * Takes blocks along with the pointer. Letting go calls `onDrop`; Escape, or the system taking the
 * pointer away, puts them back. `root` has the areas.
 */
export function useBrickDrag(root: RefObject<HTMLElement | null>, onDrop: (hand: Hand, spot: Spot) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const latest = useRef<Drag | null>(null);
  const cancel = useRef<(() => void) | null>(null);
  useEffect(() => () => cancel.current?.(), []);

  const begin = (hand: Hand, event: ReactPointerEvent) => {
    if (event.button !== 0 || cancel.current) return;
    const start = { x: event.clientX, y: event.clientY };
    let resting = { id: "", timer: 0 };
    const show = (next: Drag | null) => { latest.current = next; setDrag(next); };
    const restOn = (id: string) => {
      if (id === resting.id) return;
      window.clearTimeout(resting.timer);
      const join = () => {
        const last = latest.current;
        if (last) show({ ...last, spot: spotAt(last, id) });
      };
      resting = { id, timer: id ? window.setTimeout(join, DWELL_MS) : 0 };
    };
    const scroller = scrollerOf(root.current);
    const scrolling = window.setInterval(() => {
      const last = latest.current;
      if (!last || !scroller) return;
      const { top, bottom } = scroller.getBoundingClientRect();
      const before = scroller.scrollTop;
      if (last.y < top + SCROLL_EDGE) scroller.scrollTop -= SCROLL_STEP;
      else if (last.y > bottom - SCROLL_EDGE) scroller.scrollTop += SCROLL_STEP;
      if (scroller.scrollTop !== before) show({ ...last, spot: spotAt(last) });
    }, FRAME_MS);
    const finish = () => {
      window.clearTimeout(resting.timer);
      window.clearInterval(scrolling);
      window.removeEventListener("keydown", escape, true);
      cancel.current = null;
      show(null);
    };
    const spotAt = (point: Point, rested = latest.current?.spot?.into): Spot | null => {
      const area = areaAt(root.current, hand, point);
      const partner = area ? partnerAt(hand, area.dataset.area, point) : null;
      restOn(partner && !partner.now ? partner.id : "");
      // Off the board is off, wherever that is.
      if (!area) return hand.from === "board" ? { area: "tray", column: 0 } : null;
      const spot = spotIn(area, hand.ids, point);
      if (!partner || !(partner.now || rested === partner.id)) return spot;
      return { ...spot, before: partner.before, into: partner.id };
    };
    const move = ({ clientX: x, clientY: y }: PointerEvent) => {
      if (!latest.current && Math.hypot(x - start.x, y - start.y) < THRESHOLD) return;
      show({ ...hand, x, y, spot: spotAt({ x, y }) });
    };
    const end = () => {
      const last = latest.current;
      finish();
      if (!last) return;
      swallowClick();
      if (last.spot) onDrop(hand, last.spot);
    };
    const stop = followPointer("brick-dragging", move, end, finish);
    const escape = (key: KeyboardEvent) => {
      if (key.key !== "Escape") return;
      // It ends the drag, not the settings.
      key.preventDefault();
      key.stopPropagation();
      cancel.current?.();
    };
    cancel.current = () => { stop(); finish(); };
    window.addEventListener("keydown", escape, true);
  };
  return { drag, begin };
}

/** The click that follows a drag would open what was dragged. */
function swallowClick() {
  const swallow = (event: MouseEvent) => {
    // A key pressed right after the drop is a click of its own; it has no detail.
    if (!event.detail) return;
    event.preventDefault();
    event.stopPropagation();
  };
  window.addEventListener("click", swallow, { capture: true, once: true });
  window.setTimeout(() => window.removeEventListener("click", swallow, true), 0);
}
