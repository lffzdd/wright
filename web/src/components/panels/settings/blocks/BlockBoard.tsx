import type { KeyboardEvent, PointerEvent, ReactNode, Ref } from "react";
import { createPortal } from "react-dom";
import type { CSSProperties } from "react";
import { useT } from "../../../../i18n";
import type { BlocksView, BlockView } from "../../../../types";
import { Brick } from "./Brick";
import type { Drag } from "./useBrickDrag";

/** The base plate. What stands on it is on; those with a lock always are. */
export function BlockBoard({ view, on, drag, lit, fresh, disabled, head, ref,
  onGrab, onOpen, onPick, onRemove, onPoint,
}: {
  view: BlocksView;
  on: string[];
  drag: Drag | null;
  lit: string;
  /** The one that was just put on. */
  fresh: string;
  disabled: boolean;
  /** In front of the bricks. */
  head?: ReactNode;
  ref: Ref<HTMLDivElement>;
  onGrab: (id: string, event: PointerEvent) => void;
  /** The details of a brick with a lock, which has no card. */
  onOpen: (id: string) => void;
  onPick: (id: string) => void;
  onRemove: (id: string) => void;
  /** The brick under the pointer or with the focus; empty when there is none. */
  onPoint: (id: string) => void;
}) {
  const tr = useT();
  const byId = new Map(view.blocks.map((block) => [block.id, block]));
  const shown = on.flatMap((id) => byId.get(id) ?? []);
  const others = shown.filter(({ id }) => id !== drag?.id);
  const taken = drag && byId.get(drag.id);
  const most = Math.max(view.basic.tokens, view.project_tokens ?? 0, ...view.blocks.map(({ tokens }) => tokens));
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
    onClick={() => onPick(id)} onKeyDown={(event) => keys(event, id)}
    onFocus={() => onPoint(id)} onBlur={() => onPoint("")}
    onPointerEnter={() => onPoint(id)} onPointerLeave={() => onPoint("")} />;
  const slot = taken && drag.at !== null
    && <span key="slot" className="brick-slot" data-group={taken.group} aria-hidden="true" />;
  const place = drag?.at ?? others.length;
  return <div ref={ref} className={`brick-board${drag && drag.at !== null ? " over" : ""}`} role="group"
    aria-label={tr("web.blocks.board")}>
    {head}
    <Brick id="basic" group="basic" tokens={view.basic.tokens} most={most} lit={lit === "basic"} locked onClick={() => onOpen("basic")} />
    {Boolean(view.project_tokens) && <Brick id="project" group="basic" tokens={view.project_tokens ?? 0} most={most}
      lit={lit === "project"} locked
      onClick={() => onOpen("project")} />}
    {others.slice(0, place).map(brick)}
    {slot}
    {others.slice(place).map(brick)}
    {taken && createPortal(<div className="brick-ghost"
      style={{ "--drag-x": `${drag.x}px`, "--drag-y": `${drag.y}px` } as CSSProperties}>
      <Brick id={taken.id} group={taken.group} tokens={taken.tokens} most={most} tabIndex={-1} aria-hidden="true" />
    </div>, document.body)}
  </div>;
}
