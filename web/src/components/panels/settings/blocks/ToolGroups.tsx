import { useState } from "react";
import { LockSimple } from "@phosphor-icons/react";
import { isIdle, toolsOff } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockTool, BlockView } from "../../../../types";
import { Icon } from "../../../ui/Icon";
import { present, type Entry, type SectionContext, type SectionId } from "../entries";
import { BlockIcon } from "./BlockIcon";
import { BlockSwitch } from "./BlockSwitch";
import { ToolRow } from "./ToolRow";
import { toolText } from "./toolText";
import type { BlocksState } from "./useBlocks";

/** Every tool there is, under the block it belongs to. A search finds single tools. */
export function toolGroupEntries(ctx: SectionContext): Entry[] {
  const { tr, blocks } = ctx;
  const { view } = blocks;
  if (!view) {
    return present([!ctx.searching && { id: "tools-loading", group: "builtins", terms: "",
      node: <p className="hint settings-gated" role={blocks.error ? "alert" : "status"}>{blocks.error || tr("web.panel.loading")}</p> }]);
  }
  const groups = [{ id: "basic", tools: view.basic.tools, block: undefined }, ...view.blocks.map((block) => ({ id: block.id, tools: block.tools, block }))];
  if (ctx.searching) {
    return groups.flatMap(({ id, tools }) => tools.map((tool): Entry => {
      const { name, hint } = toolText(tool.name, tr);
      return { id: tool.name, group: "builtins", terms: [name, hint, tool.name, tr(`web.block.${id}`)].join(" "),
        node: <ul className="tool-rows"><ToolRow tool={tool} blocks={blocks} idle={isIdle(view, id)} /></ul> };
    }));
  }
  return [{ id: "tool-groups", group: "builtins", terms: "", node: <ul className="tool-groups">
    {groups.map((group) => <ToolGroup key={group.id} {...group} blocks={blocks} openSection={ctx.openSection}
      on={!group.block || view.on.includes(group.id)} />)}
  </ul> }];
}

type GroupProps = {
  id: string; tools: BlockTool[]; block?: BlockView; on: boolean; blocks: BlocksState;
  openSection: (section: SectionId) => void;
};

function ToolGroup({ id, tools, block, on, blocks, openSection }: GroupProps) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const name = tr(`web.block.${id}`);
  const off = toolsOff(tools);
  let state = tr(off ? "web.tools.count_off" : "web.tools.count", { count: tools.length, off });
  if (!on) state = tr(block?.needs ? `web.blocks.needs.${block.needs}` : "web.tools.not_on");
  const toggle = (_: string, add: boolean) => {
    const now = blocks.view?.on ?? [];
    void blocks.choose(add ? [...now, id] : now.filter((item) => item !== id));
  };
  return <li className={`tool-group${on ? "" : " off"}`} data-group={block?.group ?? "basic"} data-block={id}>
    <div className="tool-group-head">
      <button type="button" className="tool-group-name" aria-expanded={open} disabled={!tools.length}
        aria-label={tr("web.tools.show_group", { name })} onClick={() => setOpen(!open)}>
        <span className="block-tile"><BlockIcon id={id} size={15} /></span>
        <span className="tool-group-text"><strong>{name}</strong>
          <span>{tools.map((tool) => toolText(tool.name, tr).name).join(tr("web.tools.between")) || tr(`web.block.${id}.hint`)}</span></span>
      </button>
      <span className="tool-count">{state}</span>
      {tools.length > 0 && <Icon name="chevron" size={13} className={open ? "turned" : ""} />}
      <span className="tool-group-side">{block
        ? <BlockSwitch block={block} on={on} blocks={blocks} onToggle={toggle} openSection={openSection} />
        : <span className="tool-group-lock" data-tip={tr("web.blocks.group.basic")}><LockSimple size={13} aria-hidden="true" /></span>}
      </span>
    </div>
    {open && <ul className="tool-rows">{tools.map((tool) => <ToolRow key={tool.name} tool={tool} blocks={blocks}
      idle={blocks.view ? isIdle(blocks.view, id) : false} />)}</ul>}
  </li>;
}
