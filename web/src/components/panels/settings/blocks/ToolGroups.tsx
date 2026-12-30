import { useState, type ReactNode } from "react";
import { toolsOff } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockView } from "../../../../types";
import { Icon } from "../../../ui/Icon";
import { Switch } from "../../capability";
import { present, type Entry, type SectionContext } from "../entries";
import { BlockIcon } from "./BlockIcon";
import { ToolRow } from "./ToolRow";
import { toolText } from "./toolText";
import type { BlocksState } from "./useBlocks";

/**
 * The tools of these blocks, each under its own. A search finds single tools. ``more`` are the settings of a block,
 * which stand below its tools.
 */
export function toolGroupEntries(
  ctx: SectionContext, wanted: (id: string) => boolean, more: Record<string, Entry[]> = {},
): Entry[] {
  const { tr, blocks } = ctx;
  const { view } = blocks;
  if (!view) {
    return present([!ctx.searching && { id: "tools-loading", terms: "",
      node: <p className="hint settings-gated" role={blocks.error ? "alert" : "status"}>{blocks.error || tr("web.panel.loading")}</p> },
    ...Object.values(more).flat()]);
  }
  // The project's instructions are a block without tools.
  const groups = view.blocks.filter(({ id, files, tools }) => (
    !files && wanted(id) && (tools.length || more[id]?.length)));
  if (ctx.searching) {
    return [...groups.flatMap(({ id, tools }) => tools.map((tool): Entry => {
      const { name, hint } = toolText(tool.name, tr);
      return { id: tool.name, terms: [name, hint, tool.name, tr(`web.block.${id}`)].join(" "),
        node: <ul className="tool-rows"><ToolRow tool={tool} blocks={blocks} /></ul> };
    })), ...Object.values(more).flat()];
  }
  return groups.length === 0 ? [] : [{ id: "tool-groups", terms: "", node: <><ToolLegend /><ul className="tool-groups">
    {groups.map((block) => <ToolGroup key={block.id} block={block} blocks={blocks}>
      {more[block.id]?.map(({ id, node }) => <div key={id} className="settings-entry">{node}</div>)}</ToolGroup>)}
  </ul></> }];
}

/** Says once what stands at the end of each row. */
function ToolLegend() {
  const tr = useT();
  return <p className="tool-legend"><span><b>123</b>{tr("web.tools.legend_always")}</span>
    <span><i className="tool-later" aria-hidden="true" />{tr("web.tools.legend_later")}</span></p>;
}

function ToolGroup({ block, blocks, children }: { block: BlockView; blocks: BlocksState; children?: ReactNode }) {
  const tr = useT();
  const { id, tools, group, needs } = block;
  // Whoever still has to set it up came for that.
  const [open, setOpen] = useState(Boolean(children) && needs === "setup");
  const name = tr(`web.block.${id}`);
  const off = toolsOff(tools);
  const lockedBy = blocks.view?.tools_locked;
  const sole = tools.length === 1;
  const names = tools.map((tool) => toolText(tool.name, tr).name).join(tr("web.tools.between"));
  const about = sole ? toolText(tools[0].name, tr).hint : names;
  return <li className="tool-group" data-group={group} data-block={id}>
    <div className="tool-group-head">
      <button type="button" className="tool-group-name" aria-expanded={open}
        aria-label={tr("web.tools.show_group", { name })} onClick={() => setOpen(!open)}>
        <span className="block-tile"><BlockIcon id={id} size={15} /></span>
        <span className="tool-group-text"><strong>{name}</strong>
          <span>{about || tr(`web.block.${id}.hint`)}</span></span>
      </button>
      {!sole && tools.length > 0 && <span className="tool-count">
        {tr(off ? "web.tools.count_off" : "web.tools.count", { count: tools.length, off })}</span>}
      {tools.length > 0 && <Switch compact label={tr("web.tools.toggle", { name })} checked={off < tools.length}
        title={lockedBy ? tr("web.tools.locked", { name: lockedBy }) : tr("web.tools.toggle", { name })}
        disabled={Boolean(lockedBy)}
        onChange={(on) => { void blocks.switchTools(tools.map((tool) => tool.name), on); }} />}
      <Icon name="chevron" size={13} className={open ? "turned" : ""} />
    </div>
    {open && <ul className="tool-rows">{tools.map((tool) => <ToolRow key={tool.name} tool={tool} blocks={blocks} sole={sole} />)}</ul>}
    {open && children && <div className="tool-settings">{children}</div>}
  </li>;
}
