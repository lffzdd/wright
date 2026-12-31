import type { KeyboardEvent, PointerEvent, ReactNode, Ref } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../../../i18n";
import type { BlocksView, BlockView } from "../../../../types";
import { Brick } from "./Brick";
import { BrickGhost } from "./BrickGhost";
import type { Drag } from "./useBrickDrag";

/** The base plate. What stands on it is on; those with a lock always are. */
export function BlockBoard({ view, on, drag, homing, lit, fresh, disabled, head, instructions, ref,
  onHome, onGrab, onOpen, onRemove, onPoint,
}: {
  view: BlocksView;
  on: string[];
  drag: Drag | null;
  /** Let go beside the board and on its way back to its card. */
  homing: Drag | null;
  lit: string;
  /** The one that was just put on. */
  fresh: string;
  disabled: boolean;
  /** In front of the bricks. */
  head?: ReactNode;
  /** What they cost; missing where they have no brick. */
  instructions?: number;
  ref: Ref<HTMLDivElement>;
  onHome: () => void;
  onGrab: (id: string, event: PointerEvent) => void;
  onOpen: (id: string) => void;
  onRemove: (id: string) => void;
  /** The brick under the pointer or with the focus; empty when there is none. */
  onPoint: (id: string) => void;
}) {
  const tr = useT();
  const byId = new Map(view.blocks.map((block) => [block.id, block]));
  const shown = on.flatMap((id) => byId.get(id) ?? []);
  const held = drag ?? homing;
  const others = shown.filter(({ id }) => id !== held?.id);
  const taken = held && byId.get(held.id);
  const most = Math.max(view.basic.tokens, instructions ?? 0, ...view.blocks.map(({ tokens }) => tokens));
  const keys = (event: KeyboardEvent<HTMLButtonElement>, id: string) => {
    if (disabled || (event.key !== "Delete" && event.key !== "Backspace")) return;
    event.preventDefault();
    const next = event.currentTarget.nextElementSibling ?? event.currentTarget.previousElementSibling;
    if (next instanceof HTMLElement) next.focus();
    onRemove(id);
  };
  const brick = ({ id, group, tokens }: BlockView) => <Brick key={id} id={id} group={group} tokens={tokens} most={most}
    lit={id === lit} className={id === fresh ? "fresh" : ""}
    onPointerDown={(event) => { if (!disabled && event.pointerType !== "touch") onGrab(id, event); }}
    onClick={() => onOpen(id)} onKeyDown={(event) => keys(event, id)}
    onFocus={() => onPoint(id)} onBlur={() => onPoint("")}
    onPointerEnter={() => onPoint(id)} onPointerLeave={() => onPoint("")} />;
  const slot = taken && held.at !== null
    && <span key="slot" className="brick-slot" data-group={taken.group} aria-hidden="true" />;
  const place = drag?.at ?? others.length;
  return <div ref={ref} className={`brick-board${drag && drag.at !== null ? " over" : ""}`} role="group"
    aria-label={tr("web.blocks.board")}>
    {head}
    <Brick id="basic" group="basic" tokens={view.basic.tokens} most={most} lit={lit === "basic"} locked onClick={() => onOpen("basic")} />
    {instructions !== undefined && <Brick id="instructions" group="basic" tokens={instructions} most={most}
      lit={lit === "instructions"} onClick={() => onOpen("instructions")}
      onPointerEnter={() => onPoint("instructions")} onPointerLeave={() => onPoint("")} />}
    {others.slice(0, place).map(brick)}
    {slot}
    {others.slice(place).map(brick)}
    {taken && createPortal(<BrickGhost block={taken} most={most} held={held} homing={!drag} onHome={onHome} />,
      document.body)}
  </div>;
}
