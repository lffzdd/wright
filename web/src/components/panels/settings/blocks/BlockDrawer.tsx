import { useT } from "../../../../i18n";
import type { BlocksView } from "../../../../types";
import { Drawer } from "../../../ui/Drawer";
import { Icon } from "../../../ui/Icon";
import type { SectionId } from "../entries";
import { BlockIcon } from "./BlockIcon";
import { SETUP_SECTION } from "./setup";

/** One block up close: its tools, and what each part of it costs. */
export function BlockDrawer({ id, view, onClose, openSection }: {
  id: string; view: BlocksView; onClose: () => void; openSection: (section: SectionId) => void;
}) {
  const tr = useT();
  const block = view.blocks.find((item) => item.id === id);
  const project = { tokens: view.project_tokens ?? 0, prompt_tokens: view.project_tokens ?? 0, tools: [] };
  const { tokens, prompt_tokens, tools } = block ?? (id === "project" ? project : view.basic);
  const name = tr(`web.block.${id}`);
  const section = SETUP_SECTION[id];
  const head = <div className="listing-head block-head" data-group={block?.group ?? "basic"}>
    <span className="block-tile"><BlockIcon id={id} size={18} /></span>
    <div className="listing-who"><h2>{name}</h2>
      <span className="hint">{tr("web.blocks.tokens", { count: tokens.toLocaleString() })}</span></div>
  </div>;
  const footer = section && <button type="button" className="button" onClick={() => { onClose(); openSection(section); }}>
    {tr("web.blocks.open_settings", { name: tr(`web.settings.section.${section}`) })}<Icon name="chevron" size={13} />
  </button>;
  return <Drawer title={name} head={head} onClose={onClose} className="block-drawer" footer={footer || undefined}>
    <p>{tr(`web.block.${id}.about`)}</p>
    <h3>{tr("web.blocks.inside")}</h3>
    <ul className="block-parts">
      {tools.map((tool) => <li key={tool.name}><code>{tool.name}</code>
        <span>{tool.tokens ? tool.tokens.toLocaleString() : tr("web.blocks.on_demand")}</span></li>)}
      {prompt_tokens > 0 && <li><span>{tr("web.blocks.in_prompt")}</span><span>{prompt_tokens.toLocaleString()}</span></li>}
    </ul>
  </Drawer>;
}
