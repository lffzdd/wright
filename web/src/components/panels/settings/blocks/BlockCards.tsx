import type { PointerEvent } from "react";
import { shortTokens, toolsOff } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView, BlockView } from "../../../../types";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkIcon } from "../../../works/WorkIcon";
import { BlockIcon } from "./BlockIcon";
import type { Place } from "../entries";
import { filesText } from "./InstructionFiles";
import { BlockSwitch } from "./BlockSwitch";
import { setupOf } from "./setup";
import type { BlocksState } from "./useBlocks";

type Shared = {
  blocks: BlocksState;
  disabled: boolean;
  onToggle: (id: string, on: boolean) => void;
  onOpen: (id: string) => void;
  onGrab: (id: string, event: PointerEvent) => void;
  openSection: (section: Place) => void;
};

/** Every block there is, on or off. A mouse takes a card up to the board; a finger scrolls past it. */
export function BlockCards({ view, on, lit, away, ...shared }: Shared & {
  view: BlocksView; on: string[]; lit: string;
  /** In the hand, or on its way back: its place stands empty. */
  away: string;
}) {
  return <ul className="block-cards">
    {view.blocks.map((block) => <BlockCard key={block.id} block={block} on={on.includes(block.id)}
      lit={lit === block.id} away={away === block.id} {...shared} />)}
  </ul>;
}

function BlockCard({ block, on, lit, away, blocks, disabled, onToggle, onOpen, onGrab, openSection }: Shared & {
  block: BlockView; on: boolean; lit: boolean; away: boolean;
}) {
  const { name, hint } = useBrickWords()(block.id);
  const tr = useT();
  const fitted = useBrickWork(block.id);
  const loose = !on && !disabled && !block.needs;
  const says = block.files?.length ? filesText(block.files, tr) : hint;
  // The button that leads there takes the room of the reason.
  const toSetUp = Boolean(setupOf(block));
  const state = `${on ? " on" : ""}${loose ? " loose" : ""}${lit ? " lit" : ""}${away ? " away" : ""}`;
  return <li id={`block-card-${block.id}`} className={`block-card${state}`} data-group={block.group}
    data-tip={toSetUp ? `${says} · ${tr(`web.blocks.needs.${block.needs}`)}` : says}
    onPointerDown={(event) => { if (loose && event.pointerType === "mouse") onGrab(block.id, event); }}>
    {fitted ? <WorkIcon work={fitted.work} /> : <span className="block-tile"><BlockIcon id={block.id} size={15} /></span>}
    <button type="button" className="block-name" onClick={() => onOpen(block.id)}>{name}</button>
    {!toSetUp && <span className="block-cost"><BlockCost block={block} /></span>}
    <div className="block-side" onPointerDown={(event) => event.stopPropagation()}>
      <BlockSwitch block={block} on={on} blocks={blocks} onToggle={onToggle} openSection={openSection} /></div>
  </li>;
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
