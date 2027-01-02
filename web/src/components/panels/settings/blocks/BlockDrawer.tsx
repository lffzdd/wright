import { useT } from "../../../../i18n";
import { Switch } from "../../capability";
import { Drawer } from "../../../ui/Drawer";
import { Icon } from "../../../ui/Icon";
import type { Place } from "../entries";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkPicks } from "../../../works/WorkPicks";
import { WorkSources } from "../../../works/WorkSources";
import { BlockHead, BlockInside } from "./BlockInside";
import { GroupChoice } from "./GroupChoice";
import { SETUP_SECTION, toolsSection } from "./setup";
import type { BlocksState } from "./useBlocks";

/** One block up close: its tools, and what each part of it costs. */
export function BlockDrawer({ id, blocks, on, disabled, onToggle, onClose, openSection }: {
  id: string; blocks: BlocksState; on: boolean; disabled: boolean; onToggle: (id: string, on: boolean) => void;
  onClose: () => void; openSection: (section: Place) => void;
}) {
  const tr = useT();
  const words = useBrickWords();
  const fitted = useBrickWork(id);
  const { view } = blocks;
  if (!view) return null;
  const block = view.blocks.find((item) => item.id === id);
  const { tools } = block ?? view.basic;
  const { name, hint, about } = words(id);
  const section = SETUP_SECTION[id];
  const leave = (to: Place) => { onClose(); openSection(to); };
  const settings = section && <button type="button" className="button" onClick={() => leave(section)}>
    {tr("web.blocks.open_settings", { name: tr(`web.settings.section.${section}`) })}<Icon name="chevron" size={13} />
  </button>;
  const bench = fitted && <button type="button" className="button" onClick={() => { onClose(); fitted.open(); }}>
    {tr("web.work.open_bench")}<Icon name="chevron" size={13} /></button>;
  const choice = block && !block.needs
    && <BlockChoice id={id} on={on} disabled={disabled || Boolean(block.locked)} onToggle={onToggle} />;
  // One tool alone goes with its block.
  const single = !fitted && block && tools.length > 1 && <button type="button" className="text-button"
    data-tip={tr("web.blocks.change_tools_hint")} onClick={() => leave(toolsSection(id))}>
    {tr("web.blocks.change_tools")}<Icon name="chevron" size={11} /></button>;
  const footer = (choice || single || settings) && <>{choice}{single}{settings}{bench}</>;
  return <Drawer title={name} head={<BlockHead id={id} view={view} />} onClose={onClose} className="block-drawer" footer={footer || undefined}>
    {fitted && hint && <p>{hint}</p>}
    <p>{about}</p>
    {block && !fitted && <GroupChoice id={id} view={view} onArrange={(columns) => { void blocks.arrange(columns); }} />}
    {id === "knowledge" && <WorkSources />}
    {id === "mcp" && <WorkPicks kind="servers" />}
    {id === "skills" && <WorkPicks kind="skills" />}
    {!fitted && <BlockInside id={id} view={view} projectId={blocks.projectId} model={blocks.model} />}
  </Drawer>;
}

/** The switch at the foot of a drawer. */
export function BlockChoice({ id, on, disabled, onToggle }: {
  id: string; on: boolean; disabled: boolean; onToggle: (id: string, on: boolean) => void;
}) {
  const tr = useT();
  const { name } = useBrickWords()(id);
  return <span className="block-choice">
    <Switch label={name} checked={on} disabled={disabled} onChange={(next) => onToggle(id, next)} />
    {tr(on ? "web.blocks.on" : "web.blocks.off")}</span>;
}
