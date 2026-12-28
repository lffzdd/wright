import { useT } from "../../../../i18n";
import type { BlockView } from "../../../../types";
import { useBrickWords } from "../../../works/workBricks";
import { Switch } from "../../capability";
import type { SectionId } from "../entries";
import { SETUP_SECTION } from "./setup";
import type { BlocksState } from "./useBlocks";

/** Puts a block on and takes it off, or leads to what has to be set up first. */
export function BlockSwitch({ block, on, blocks, onToggle, openSection }: {
  block: BlockView; on: boolean; blocks: BlocksState; onToggle: (id: string, on: boolean) => void;
  openSection: (section: SectionId) => void;
}) {
  const tr = useT();
  const { id, needs, tools } = block;
  const { name } = useBrickWords()(id);
  const setup = SETUP_SECTION[id];
  if (needs === "tools") {
    // Every tool is off by its own switch, so putting the block on means those.
    const names = [...new Set(tools.flatMap((tool) => (tool.off ? [tool.name, tool.off] : [])))];
    return <Switch compact label={name} checked={false} disabled={Boolean(blocks.view?.tools_locked)}
      onChange={() => { void blocks.switchTools(names, true); }} />;
  }
  if (needs) {
    return needs !== "system" && setup && <button type="button" className="button sbtn" onClick={() => openSection(setup)}>
      {tr("web.blocks.set_up")}</button>;
  }
  const locked = block.locked || blocks.view?.locked;
  return <Switch compact label={name} checked={on} disabled={Boolean(locked)}
    title={locked ? tr("web.blocks.locked", { name: locked }) : name} onChange={(next) => onToggle(id, next)} />;
}
