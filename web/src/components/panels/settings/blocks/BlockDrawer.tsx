import { useT } from "../../../../i18n";
import { isIdle, toolsOff } from "../../../../blocks";
import { Switch } from "../../capability";
import { Drawer } from "../../../ui/Drawer";
import { Icon } from "../../../ui/Icon";
import type { SectionId } from "../entries";
import { useBrickWords, useBrickWork } from "../../../works/workBricks";
import { WorkSources } from "../../../works/WorkSources";
import { BlockIcon } from "./BlockIcon";
import { SETUP_SECTION } from "./setup";
import { ToolRow } from "./ToolRow";
import type { BlocksState } from "./useBlocks";

/** One block up close: its tools, and what each part of it costs. */
export function BlockDrawer({ id, blocks, on, disabled, onToggle, onClose, openSection, note }: {
  id: string; blocks: BlocksState; on: boolean; disabled: boolean; onToggle: (id: string, on: boolean) => void;
  /** Above the tools. */
  note?: string;
  onClose: () => void; openSection: (section: SectionId) => void;
}) {
  const tr = useT();
  const words = useBrickWords();
  const fitted = useBrickWork(id);
  const { view } = blocks;
  if (!view) return null;
  const block = view.blocks.find((item) => item.id === id);
  const project = { tokens: view.project_tokens ?? 0, prompt_tokens: view.project_tokens ?? 0, tools: [] };
  const { tokens, prompt_tokens, tools } = block ?? (id === "project" ? project : view.basic);
  const { name, hint, about } = words(id);
  const off = toolsOff(tools);
  const section = SETUP_SECTION[id];
  const head = <div className="listing-head block-head" data-group={block?.group ?? "basic"}>
    <span className="block-tile"><BlockIcon id={id} size={18} /></span>
    <div className="listing-who"><h2>{name}</h2>
      <span className="hint">{tr("web.blocks.tokens", { count: tokens.toLocaleString() })}{off > 0 && ` · ${tr("web.blocks.tools_off", { count: off })}`}</span></div>
  </div>;
  const settings = section && <button type="button" className="button" onClick={() => { onClose(); openSection(section); }}>
    {tr("web.blocks.open_settings", { name: tr(`web.settings.section.${section}`) })}<Icon name="chevron" size={13} />
  </button>;
  const bench = fitted && <button type="button" className="button" onClick={() => { onClose(); fitted.open(); }}>
    {tr("web.work.open_bench")}<Icon name="chevron" size={13} /></button>;
  const choice = block && !block.needs && <span className="block-choice">
    <Switch label={name} checked={on} disabled={disabled || Boolean(block.locked)}
      onChange={(next) => onToggle(id, next)} />
    {tr(on ? "web.blocks.on" : "web.blocks.off")}</span>;
  const footer = (choice || settings) && <>{choice}{settings}{bench}</>;
  return <Drawer title={name} head={head} onClose={onClose} className="block-drawer" footer={footer || undefined}>
    {fitted && hint && <p>{hint}</p>}
    <p>{about}</p>
    {id === "knowledge" && <WorkSources />}
    {!fitted && <><h3>{tr("web.blocks.inside")}</h3>
    {note && <p className="hint">{note}</p>}
    <ul className="tool-rows">
      {tools.map((tool) => <ToolRow key={tool.name} tool={tool} blocks={blocks} idle={isIdle(view, id)} />)}
      {prompt_tokens > 0 && <li className="tool-prompt"><span>{tr("web.blocks.in_prompt")}</span><span>{prompt_tokens.toLocaleString()}</span></li>}
    </ul></>}
  </Drawer>;
}
