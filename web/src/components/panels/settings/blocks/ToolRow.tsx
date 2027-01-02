import { useState } from "react";
import { useT } from "../../../../i18n";
import type { BlockTool } from "../../../../types";
import { Icon } from "../../../ui/Icon";
import { Switch } from "../../capability";
import { ToolTold } from "./ToolTold";
import { toolText } from "./toolText";
import type { BlocksState } from "./useBlocks";
import { Tag } from "../../../ui/Tag";

/** One tool: what it is for, what it costs and its switch. Opened, it shows what the model is told. */
export function ToolRow({ tool, blocks, sole = false }: {
  tool: BlockTool;
  /** Without `switchTools` it is only shown: it is switched on the page of the tools, for every preset. */
  blocks: Pick<BlocksState, "view" | "projectId"> & Partial<Pick<BlocksState, "switchTools">>;
  /** The only one of its group, whose heading has the name and the switch. */
  sole?: boolean;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const { name, hint } = toolText(tool.name, tr);
  const lockedBy = blocks.view?.tools_locked;
  const { switchTools } = blocks;
  const needed = tool.off && tool.off !== tool.name ? toolText(tool.off, tr).name : "";
  let why = name;
  if (needed) why = tr("web.tools.off_with", { name: needed });
  if (lockedBy) why = tr("web.tools.locked", { name: lockedBy });
  return <li className={`tool-row${tool.off ? " off" : ""}`} data-tool={tool.name}>
    <div className="tool-line">
      <button type="button" className="tool-name" aria-expanded={open} aria-label={tr("web.tools.show_told", { name })}
        onClick={() => setOpen(!open)}>
        <Icon name="chevron" size={12} />
        <span>{!sole && <strong>{name}</strong>}<code>{tool.name}</code></span>
      </button>
      {tool.covered && !tool.off
        ? <span className="tool-cost" data-tip={tr("web.tools.covered_tip")}>{tr("web.tools.covered")}</span>
        : <ToolCost tokens={tool.tokens} />}
      {switchTools && !sole && <Switch compact label={tr("web.tools.toggle", { name })} title={why} checked={!tool.off}
        disabled={Boolean(needed || lockedBy)}
        onChange={(on) => { void switchTools([tool.name], on); }} />}
      {!switchTools && tool.off && <Tag>{tr("web.tools.is_off")}</Tag>}
    </div>
    {hint && <p className="hint">{hint}</p>}
    {needed && <p className="hint">{tr("web.tools.off_with", { name: needed })}</p>}
    {open && <ToolTold name={tool.name} projectId={blocks.projectId} />}
  </li>;
}

/** What it adds to every request; in words for one that adds nothing before it is used. */
function ToolCost({ tokens }: { tokens: number }) {
  const tr = useT();
  const count = tokens.toLocaleString();
  return <span className="tool-cost" data-tip={tokens ? tr("web.tools.tokens_tip", { count }) : tr("web.blocks.on_demand_tip")}>
    {tokens ? count : tr("web.blocks.on_demand")}</span>;
}
