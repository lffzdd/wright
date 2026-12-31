import type { ReactNode } from "react";
import { useT } from "../../i18n";
import type { Work, WorkPatch } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { Drawer } from "../ui/Drawer";
import { useDraftText } from "./useDraftText";

/** The instructions up close, which is where they are written. */
export function InstructionsDrawer({ work, save, choice, onStore, onClose }: {
  work: Work;
  save: (values: WorkPatch) => void;
  /** The switch of the brick. */
  choice: ReactNode;
  /** Saves what was changed; missing while there is nothing to save, or a new one is yet to be created. */
  onStore?: () => void;
  onClose: () => void;
}) {
  const tr = useT();
  const text = useDraftText(work.instructions, (instructions) => save({ instructions }));
  const { ready_instructions: ready } = work;
  const changed = typeof ready === "string" && ready.trim() !== work.instructions.trim();
  const name = tr("web.block.instructions");
  const head = <div className="listing-head block-head" data-group="basic">
    <span className="block-tile"><BlockIcon id="instructions" size={18} /></span>
    <div className="listing-who"><h2>{name}</h2>
      <span className="hint">{tr("web.blocks.tokens", { count: work.instruction_tokens.toLocaleString() })}</span></div>
  </div>;
  const footer = <>
    {choice}
    {changed && <button type="button" className="text-button" onClick={() => save({ instructions: ready })}>
      {tr("web.block.instructions.restore")}</button>}
    {onStore && <button type="button" className="button primary" onClick={onStore}>{tr("web.work.save")}</button>}
  </>;
  return <Drawer title={name} head={head} onClose={onClose} className="block-drawer" footer={footer}>
    <p>{tr("web.block.instructions.about")}{typeof ready === "string" && ` ${tr("web.block.instructions.ready")}`}</p>
    <textarea {...text} className="instructions-text" autoFocus rows={12} maxLength={20_000} aria-label={name}
      placeholder={tr("web.work.instructions_hint")} />
  </Drawer>;
}
