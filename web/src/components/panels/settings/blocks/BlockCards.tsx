import type { PointerEvent } from "react";
import { useT } from "../../../../i18n";
import type { BlocksView, BlockView } from "../../../../types";
import { Switch } from "../../capability";
import { BlockIcon } from "./BlockIcon";
import { SETUP_SECTION } from "./setup";
import type { SectionId } from "../entries";

type Shared = {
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

function BlockCard({ block, on, lit, disabled, onToggle, onOpen, onGrab, openSection }: Shared & {
  block: BlockView; on: boolean; lit: boolean;
}) {
  const tr = useT();
  const name = tr(`web.block.${block.id}`);
  const setup = block.needs && block.needs !== "system" ? SETUP_SECTION[block.id] : undefined;
  const loose = !on && !disabled && !block.needs;
  return <li id={`block-card-${block.id}`} className={`block-card${on ? " on" : ""}${loose ? " loose" : ""}${lit ? " lit" : ""}`} data-group={block.group}
    onPointerDown={(event) => { if (loose && event.pointerType === "mouse") onGrab(block.id, event); }}>
    <span className="block-tile"><BlockIcon id={block.id} size={17} /></span>
    <div className="block-text">
      <button type="button" className="block-name" onClick={() => onOpen(block.id)}>{name}</button>
      <p>{tr(`web.block.${block.id}.hint`)}</p>
      <p className="block-cost"><BlockCost block={block} /></p>
    </div>
    <div className="block-side" onPointerDown={(event) => event.stopPropagation()}>{block.needs
      ? setup && <button type="button" className="button sbtn" onClick={() => openSection(setup)}>{tr("web.blocks.set_up")}</button>
      : <Switch compact label={name} checked={on} disabled={disabled || Boolean(block.locked)}
        title={block.locked ? tr("web.blocks.locked", { name: block.locked }) : name}
        onChange={(next) => onToggle(block.id, next)} />}</div>
  </li>;
}

export function BlockCost({ block }: { block: BlockView }) {
  const tr = useT();
  if (block.needs) return tr(`web.blocks.needs.${block.needs}`);
  if (block.unmeasured) return tr("web.blocks.unmeasured");
  return tr("web.blocks.tokens", { count: block.tokens.toLocaleString() });
}
