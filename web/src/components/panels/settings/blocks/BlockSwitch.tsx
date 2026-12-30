import { useT } from "../../../../i18n";
import type { BlockView } from "../../../../types";
import { useBrickWords } from "../../../works/workBricks";
import { Switch } from "../../capability";
import type { SectionId } from "../entries";
import { setupOf } from "./setup";
import type { BlocksState } from "./useBlocks";

/** Puts a block on and takes it off, or leads to what has to be set up first. */
export function BlockSwitch({ block, on, blocks, onToggle, openSection }: {
  block: BlockView; on: boolean; blocks: BlocksState; onToggle: (id: string, on: boolean) => void;
  openSection: (section: SectionId) => void;
}) {
  const tr = useT();
  const { id, needs } = block;
  const { name } = useBrickWords()(id);
  const setup = setupOf(block);
  if (needs) {
    return setup && <button type="button" className="button sbtn" onClick={() => openSection(setup)}>
      {tr("web.blocks.set_up")}</button>;
  }
  const locked = block.locked || blocks.view?.locked;
  return <Switch compact label={name} checked={on} disabled={Boolean(locked)}
    title={locked ? tr("web.blocks.locked", { name: locked }) : name} onChange={(next) => onToggle(id, next)} />;
}
