import type { PointerEvent } from "react";
import { toolsOff } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlocksView, BlockView } from "../../../../types";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkIcon } from "../../../works/WorkIcon";
import { BlockIcon } from "./BlockIcon";
import type { SectionId } from "../entries";
import { filesText } from "./InstructionFiles";
import { BlockSwitch } from "./BlockSwitch";
import type { BlocksState } from "./useBlocks";

type Shared = {
  blocks: BlocksState;
  disabled: boolean;
  onToggle: (id: string, on: boolean) => void;
  onOpen: (id: string) => void;
  onGrab: (id: string, event: PointerEvent) => void;
  openSection: (section: SectionId) => void;
};

/** Every block there is, on or off. A mouse takes a card up to the board; a finger scrolls past it. */
export function BlockCards({ view, on, lit, ...shared }: Shared & { view: BlocksView; on: string[]; lit: string }) {
  return <ul className="block-cards">
    {view.blocks.map((block) => <BlockCard key={block.id} block={block} on={on.includes(block.id)}
      lit={lit === block.id} {...shared} />)}
  </ul>;
}

function BlockCard({ block, on, lit, blocks, disabled, onToggle, onOpen, onGrab, openSection }: Shared & {
  block: BlockView; on: boolean; lit: boolean;
}) {
  const { name, hint } = useBrickWords()(block.id);
  const tr = useT();
  const fitted = useBrickWork(block.id);
  const loose = !on && !disabled && !block.needs;
  return <li id={`block-card-${block.id}`} className={`block-card${on ? " on" : ""}${loose ? " loose" : ""}${lit ? " lit" : ""}`} data-group={block.group}
    onPointerDown={(event) => { if (loose && event.pointerType === "mouse") onGrab(block.id, event); }}>
    {fitted ? <WorkIcon work={fitted.work} size="medium" />
      : <span className="block-tile"><BlockIcon id={block.id} size={17} /></span>}
    <div className="block-text">
      <button type="button" className="block-name" onClick={() => onOpen(block.id)}>{name}</button>
      <p>{block.files?.length ? filesText(block.files, tr) : hint}</p>
      <p className="block-cost"><BlockCost block={block} /></p>
    </div>
    <div className="block-side" onPointerDown={(event) => event.stopPropagation()}><BlockSwitch block={block} on={on} blocks={blocks} onToggle={onToggle} openSection={openSection} /></div>
  </li>;
}

export function BlockCost({ block }: { block: BlockView }) {
  const tr = useT();
  if (block.needs) return tr(`web.blocks.needs.${block.needs}`);
  if (block.unmeasured) return tr("web.blocks.unmeasured");
  if (block.files && !block.files.length) return tr("web.blocks.files_none");
  const off = toolsOff(block.tools);
  const cost = tr("web.blocks.tokens", { count: block.tokens.toLocaleString() });
  return off ? `${cost} · ${tr("web.blocks.tools_off", { count: off })}` : cost;
}
