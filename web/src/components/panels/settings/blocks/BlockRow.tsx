import type { PointerEvent } from "react";
import { LockSimple } from "@phosphor-icons/react";
import { shortTokens } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockView } from "../../../../types";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkIcon } from "../../../works/WorkIcon";
import type { Bench } from "./bench";
import { BlockIcon } from "./BlockIcon";
import { BlockSwitch } from "./BlockSwitch";
import { costText } from "./cost";
import { filesText } from "./InstructionFiles";
import type { Hand } from "./layout";

/** One block, on or off: with its number, and its switch in the tray. A long name is cut, and whole in the tip.
    A mouse takes it along; a finger scrolls past it. */
export function BlockRow({ block, hand, bench }: {
  block: BlockView; bench: Bench;
  /** What taking it means, and from which area. */
  hand: Hand;
}) {
  const tr = useT();
  const { name, hint } = useBrickWords()(block.id);
  const fitted = useBrickWork(block.id);
  const { id, needs } = block;
  const { disabled, drag, fresh, lit } = bench;
  const on = bench.view.on.includes(id);
  const inTray = hand.from === "tray";
  // On the board one that is off only marks its place in the group.
  const loose = !disabled && (on || inTray);
  const says = block.files?.length ? filesText(block.files, tr) : hint;
  const state = [
    on && "on", loose && "loose", id === lit && "lit", fresh.includes(id) && "fresh",
    drag?.from === hand.from && drag.ids.includes(id) && "away", hand.kind !== "inside" && drag?.spot?.area === hand.from && drag.spot.into === id && "joining",
  ].filter(Boolean).join(" ");
  const grab = (event: PointerEvent) => { if (loose && event.pointerType !== "touch") bench.grab(hand, event); };
  return <div className={`block-card ${state}`.trim()} data-group={block.group} data-brick={id} data-holds={id}
    data-tip={[name, says, costText(block, tr)].filter(Boolean).join(" · ")} onPointerDown={grab}
    onPointerEnter={() => bench.point(id)} onPointerLeave={() => bench.point("")}>
    {fitted ? <WorkIcon work={fitted.work} />
      : <span className="block-tile"><BlockIcon id={id} size={15} /></span>}
    <button type="button" className="block-name" onClick={() => bench.open(id)}>{name}</button>
    {!needs && !block.unmeasured && <span className="block-cost">{shortTokens(block.tokens)}</span>}
    {inTray && <div className="block-side" onPointerDown={(event) => event.stopPropagation()}>
      <BlockSwitch block={block} on={on} blocks={bench.blocks} onToggle={(one, add) => bench.toggle([one], add)}
        openSection={bench.openSection} /></div>}
  </div>;
}

/** The built-in rules, which are always on. */
export function LockedRow({ tokens, lit, onOpen }: { tokens: number; lit: boolean; onOpen: () => void }) {
  const tr = useT();
  const { name } = useBrickWords()("basic");
  return <div className={`block-card on${lit ? " lit" : ""}`} data-group="basic" data-brick="basic">
    <span className="block-tile"><BlockIcon id="basic" size={15} /></span>
    <button type="button" className="block-name" aria-label={tr("web.blocks.brick_locked", { name })}
      onClick={onOpen}>{name}</button>
    <span className="block-cost">{shortTokens(tokens)}</span>
    <LockSimple size={12} aria-hidden="true" />
  </div>;
}
