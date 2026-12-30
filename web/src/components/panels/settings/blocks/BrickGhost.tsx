import { useEffectEvent, useLayoutEffect, useRef, type CSSProperties } from "react";
import type { BlockView } from "../../../../types";
import { Brick } from "./Brick";
import type { Drag } from "./useBrickDrag";

const FLIGHT_MS = 240;

/** The brick in the hand. Let go beside the board, it flies back to its card. */
export function BrickGhost({ block, most, held, homing, onHome }: {
  block: BlockView; most: number; held: Drag; homing: boolean; onHome: () => void;
}) {
  const ghost = useRef<HTMLDivElement>(null);
  const home = useEffectEvent(onHome);
  const { x, y } = held;
  useLayoutEffect(() => {
    if (!homing) return undefined;
    const card = document.getElementById(`block-card-${block.id}`)?.getBoundingClientRect();
    if (!card || !ghost.current) { home(); return undefined; }
    const flight = ghost.current.animate(
      { transform: `translate(${card.left - x}px, ${card.top - y}px)`, width: `${card.width}px` },
      { duration: FLIGHT_MS, easing: "cubic-bezier(.2, .7, .3, 1)", fill: "forwards" },
    );
    flight.onfinish = () => home();
    return () => flight.cancel();
  }, [homing, block.id, x, y]);
  return <div ref={ghost} className="brick-ghost" style={{ "--drag-x": `${x}px`, "--drag-y": `${y}px` } as CSSProperties}>
    <Brick id={block.id} group={block.group} tokens={block.tokens} most={most} tabIndex={-1} aria-hidden="true" />
  </div>;
}
