import { useEffect, useState } from "react";
import { api } from "../../../../api";
import { useT } from "../../../../i18n";
import type { BlockTool, ToolText } from "../../../../types";
import { Icon } from "../../../ui/Icon";
import { Switch } from "../../capability";
import { messageOf } from "../resources";
import { toolText } from "./toolText";
import type { BlocksState } from "./useBlocks";

/** One tool: what it is for, what it costs and its switch. Opened, it shows what the model is told. */
export function ToolRow({ tool, blocks, fixed = false, sole = false }: {
  tool: BlockTool; blocks: BlocksState;
  /** Only shown: it is switched on the page of the tools, for every preset. */
  fixed?: boolean;
  /** The only one of its group, whose heading has the name and the switch. */
  sole?: boolean;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const { name, hint } = toolText(tool.name, tr);
  const lockedBy = blocks.view?.tools_locked;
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
      <ToolCost tokens={tool.tokens} />
      {!fixed && !sole && <Switch compact label={tr("web.tools.toggle", { name })} title={why} checked={!tool.off}
        disabled={Boolean(needed || lockedBy)}
        onChange={(on) => { void blocks.switchTools([tool.name], on); }} />}
      {fixed && tool.off && <span className="tag">{tr("web.tools.is_off")}</span>}
    </div>
    {hint && <p className="hint">{hint}</p>}
    {needed && <p className="hint">{tr("web.tools.off_with", { name: needed })}</p>}
    {open && <Told name={tool.name} projectId={blocks.projectId} />}
  </li>;
}

/** What it adds to every request; a ring for one that adds nothing before it is used. */
function ToolCost({ tokens }: { tokens: number }) {
  const tr = useT();
  if (tokens) return <span className="tool-cost">{tokens.toLocaleString()}</span>;
  return <span className="tool-cost"><span className="tool-later" role="img" aria-label={tr("web.blocks.on_demand")}
    data-tip={tr("web.blocks.on_demand")} /></span>;
}

function Told({ name, projectId }: { name: string; projectId: string | null }) {
  const tr = useT();
  const [text, setText] = useState<ToolText | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    api.toolText(projectId, name).then(
      (next) => { if (current) setText(next); },
      (reason) => { if (current) setError(messageOf(reason)); },
    );
    return () => { current = false; };
  }, [name, projectId]);
  if (!text) return <p className="hint" role={error ? "alert" : "status"}>{error || tr("web.panel.loading")}</p>;
  return <div className="tool-told">
    <h4>{tr("web.tools.told")}</h4>
    {text.on_demand && <p className="hint">{tr("web.tools.told_later")}</p>}
    <p className="tool-words">{text.description}</p>
    <h4>{tr("web.tools.parameters")}</h4>
    <pre>{JSON.stringify(text.parameters, null, 2)}</pre>
  </div>;
}
