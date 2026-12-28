import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { followPointer } from "../../../ui/pointerDrag";

/** Moving less than this is a click. */
const THRESHOLD = 5;
/** How far beside the board still counts as on it. */
const MARGIN = 12;

export type Drag = {
  id: string;
  x: number;
  y: number;
  /** Where it would go among the others; null beside the board. */
  at: number | null;
};

/** The place among the bricks of a board, read as lines of text. */
function placeAt(board: HTMLElement, id: string, x: number, y: number): number | null {
  const area = board.getBoundingClientRect();
  const inside = x > area.left - MARGIN && x < area.right + MARGIN && y > area.top - MARGIN && y < area.bottom + MARGIN;
  if (!inside) return null;
  const others = Array.from(board.querySelectorAll<HTMLElement>("[data-brick]:not(.locked)"))
    .filter((brick) => brick.dataset.brick !== id);
  const next = others.findIndex((brick) => {
    const box = brick.getBoundingClientRect();
    return y < box.top - MARGIN || (y < box.bottom + MARGIN / 2 && x < box.left + box.width / 2);
  });
  return next < 0 ? others.length : next;
}

/** The set after the drop. */
export function dropped(on: readonly string[], drag: Pick<Drag, "id" | "at">): string[] {
  const rest = on.filter((id) => id !== drag.id);
  if (drag.at !== null) rest.splice(drag.at, 0, drag.id);
  return rest;
}

/**
 * Takes a card or a brick along with the pointer. Letting go calls `onDrop`; Escape, or the system taking the
 * pointer away, puts it back.
 */
export function useBrickDrag(board: RefObject<HTMLElement | null>, onDrop: (drag: Drag) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const latest = useRef<Drag | null>(null);
  const cancel = useRef<(() => void) | null>(null);
  useEffect(() => () => cancel.current?.(), []);

  const begin = (id: string, event: ReactPointerEvent) => {
    if (event.button !== 0 || cancel.current) return;
    const start = { x: event.clientX, y: event.clientY };
    const show = (next: Drag | null) => { latest.current = next; setDrag(next); };
    const finish = () => {
      window.removeEventListener("keydown", escape, true);
      cancel.current = null;
      show(null);
    };
    const move = ({ clientX: x, clientY: y }: PointerEvent) => {
      if (!latest.current && Math.hypot(x - start.x, y - start.y) < THRESHOLD) return;
      show({ id, x, y, at: board.current ? placeAt(board.current, id, x, y) : null });
    };
    const end = () => {
      const last = latest.current;
      finish();
      if (!last) return;
      swallowClick();
      onDrop(last);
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
