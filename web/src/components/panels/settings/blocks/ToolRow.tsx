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
export function ToolRow({ tool, blocks, idle = false }: {
  tool: BlockTool; blocks: BlocksState;
  /** Its block is not on. */
  idle?: boolean;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const { name, hint } = toolText(tool.name, tr);
  const lockedBy = blocks.view?.tools_locked;
  const needed = tool.off && tool.off !== tool.name ? toolText(tool.off, tr).name : "";
  let why = name;
  if (needed) why = tr("web.tools.off_with", { name: needed });
  if (idle) why = tr("web.tools.idle");
  if (lockedBy) why = tr("web.tools.locked", { name: lockedBy });
  return <li className={`tool-row${tool.off || idle ? " off" : ""}`} data-tool={tool.name}>
    <div className="tool-line">
      <button type="button" className="tool-name" aria-expanded={open} aria-label={tr("web.tools.show_told", { name })}
        onClick={() => setOpen(!open)}>
        <Icon name="chevron" size={12} />
        <span><strong>{name}</strong><code>{tool.name}</code></span>
      </button>
      <span className="tool-cost">{tool.tokens ? tool.tokens.toLocaleString() : tr("web.blocks.on_demand")}</span>
      <Switch compact label={tr("web.tools.toggle", { name })} title={why} checked={!tool.off}
        disabled={Boolean(needed || lockedBy || idle)}
        onChange={(on) => { void blocks.switchTools([tool.name], on); }} />
    </div>
    {hint && <p className="hint">{hint}</p>}
    {needed && <p className="hint">{tr("web.tools.off_with", { name: needed })}</p>}
    {open && <Told name={tool.name} projectId={blocks.projectId} />}
  </li>;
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
