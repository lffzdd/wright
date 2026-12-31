import { useState } from "react";
import { api } from "../../../../api";
import { useT } from "../../../../i18n";
import { ContentBody } from "../../../inspector/ItemContent";
import { Icon } from "../../../ui/Icon";
import { useLoaded } from "./useLoaded";

/** What a block adds to the instructions of every request; opened, word for word. */
export function PromptRow({ id, tokens, projectId, model }: {
  id: string; tokens: number; projectId: string | null; model?: string;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  return <li className="tool-row">
    <div className="tool-line">
      <button type="button" className="tool-name" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="chevron" size={12} /><span><strong>{tr("web.blocks.in_prompt")}</strong></span></button>
      <span className="tool-cost" data-tip={tr("web.tools.tokens_tip", { count: tokens.toLocaleString() })}>{tokens.toLocaleString()}</span>
    </div>
    {open && <Words id={id} projectId={projectId} model={model} />}
  </li>;
}

function Words({ id, projectId, model }: { id: string; projectId: string | null; model?: string }) {
  const tr = useT();
  const { value, error } = useLoaded(`${projectId}/${model}/${id}`, () => api.blockPrompt(projectId, id, model));
  if (!value) return <p className="hint" role={error ? "alert" : "status"}>{error || tr("web.panel.loading")}</p>;
  return <div className="tool-told">
    <header><h4 data-tip={tr("web.blocks.in_prompt_hint")}>{tr("web.tools.told")}</h4></header>
    <ContentBody text={value.text} prose />
  </div>;
}
