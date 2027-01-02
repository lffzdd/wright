import { useEffect, useRef, useState, type ReactNode } from "react";
import { toolsOff, withSearch } from "../../../../blocks";
import { useT } from "../../../../i18n";
import type { BlockView } from "../../../../types";
import { Icon } from "../../../ui/Icon";
import { Switch } from "../../capability";
import type { Entry } from "../entries";
import { BlockIcon } from "./BlockIcon";
import { ToolRow } from "./ToolRow";
import { toolText } from "./toolText";
import type { BlocksState } from "./useBlocks";

/** The settings of a block, which stand below its tools. */
export type GroupSettings = Record<string, Entry[]>;

/** The blocks with something to switch or set; the project's instructions are one without tools. */
export function blocksWithTools(
  blocks: BlocksState, wanted: (id: string) => boolean, more: GroupSettings = {},
): BlockView[] {
  // A switch is for every preset, also for those that search without commands.
  return (blocks.view ? withSearch(blocks.view, []) : []).filter(({ id, files, tools }) => (
    !files && wanted(id) && (tools.length || more[id]?.length)));
}

/** The tools of these blocks, each under its own. ``unfold`` names one that is open from the start. */
export function toolGroups(
  { tr, blocks }: { tr: ReturnType<typeof useT>; blocks: BlocksState },
  wanted: (id: string) => boolean, more: GroupSettings = {}, unfold = "",
) {
  if (!blocks.view) {
    return <p className="hint settings-gated" role={blocks.error ? "alert" : "status"}>
      {blocks.error || tr("web.panel.loading")}</p>;
  }
  const groups = blocksWithTools(blocks, wanted, more);
  return groups.length > 0 && <ul className="tool-groups">
    {groups.map((block) => <ToolGroup key={block.id} block={block} blocks={blocks} unfold={block.id === unfold}>
      {more[block.id]?.map(({ id, node }) => <div key={id} className="settings-entry">{node}</div>)}</ToolGroup>)}
  </ul>;
}

function ToolGroup({ block, blocks, unfold, children }: {
  block: BlockView; blocks: BlocksState; unfold: boolean; children?: ReactNode;
}) {
  const tr = useT();
  const { id, tools, group, needs } = block;
  // Whoever still has to set it up came for that.
  const [open, setOpen] = useState(unfold || (Boolean(children) && needs === "setup"));
  const row = useRef<HTMLLIElement>(null);
  useEffect(() => { if (unfold) row.current?.scrollIntoView?.({ block: "center" }); }, [unfold]);
  const name = tr(`web.block.${id}`);
  const off = toolsOff(tools);
  const lockedBy = blocks.view?.tools_locked;
  const sole = tools.length === 1;
  const names = tools.map((tool) => toolText(tool.name, tr).name).join(tr("web.tools.between"));
  const about = sole ? toolText(tools[0].name, tr).hint : names;
  return <li ref={row} className="tool-group" data-group={group} data-block={id}>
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
