import type { PointerEvent } from "react";
import { LockSimple } from "@phosphor-icons/react";
import { shortTokens, toolsOff } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockView } from "../../../../types";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkIcon } from "../../../works/WorkIcon";
import type { Bench } from "./bench";
import { BlockIcon } from "./BlockIcon";
import { BlockSwitch } from "./BlockSwitch";
import { filesText } from "./InstructionFiles";
import type { Hand } from "./layout";
import { setupOf } from "./setup";

/** One block, on or off, with its switch in the tray. A mouse takes it along; a finger scrolls past it. */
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
  const loose = !disabled && (on || (inTray && !needs));
  const says = block.files?.length ? filesText(block.files, tr) : hint;
  // The button that leads there takes the room of the reason.
  const toSetUp = inTray && Boolean(setupOf(block));
  const state = [
    on && "on", loose && "loose", id === lit && "lit", fresh.includes(id) && "fresh",
    drag?.from === hand.from && drag.ids.includes(id) && "away", drag?.spot?.into === id && "joining",
  ].filter(Boolean).join(" ");
  const grab = (event: PointerEvent) => { if (loose && event.pointerType !== "touch") bench.grab(hand, event); };
  return <div className={`block-card ${state}`.trim()} data-group={block.group} data-brick={id} data-holds={id}
    data-tip={toSetUp ? `${says} · ${tr(`web.blocks.needs.${needs}`)}` : says} onPointerDown={grab}
    onPointerEnter={() => bench.point(id)} onPointerLeave={() => bench.point("")}>
    {fitted ? <WorkIcon work={fitted.work} />
      : <span className="block-tile"><BlockIcon id={id} size={15} /></span>}
    <button type="button" className="block-name" onClick={() => bench.open(id)}>{name}</button>
    {!toSetUp && <span className={`block-cost${needs || block.files?.length === 0 ? " reason" : ""}`}><BlockCost block={block} /></span>}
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

/** The number, or why there is none. */
export function BlockCost({ block }: { block: BlockView }) {
  const tr = useT();
  if (block.needs) return tr(`web.blocks.needs.${block.needs}`);
  if (block.unmeasured) return null;
  if (block.files && !block.files.length) return tr("web.blocks.files_none");
  if (!block.tokens && block.tools.length) return tr("web.blocks.on_demand");
  const off = toolsOff(block.tools);
  const cost = shortTokens(block.tokens);
  return off ? `${tr("web.blocks.tools_off", { count: off })} · ${cost}` : cost;
}
