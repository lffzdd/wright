import { useState } from "react";
import { api } from "../../../../api";
import { useCopyFeedback } from "../../../../app/useCopyFeedback";
import { useT } from "../../../../i18n";
import type { ToolText } from "../../../../types";
import { ContentBody } from "../../../inspector/ItemContent";
import { Icon } from "../../../ui/Icon";
import { SegmentedControl } from "../../../ui/SegmentedControl";
import { ToolParameters } from "./ToolParameters";
import { useLoaded } from "./useLoaded";

type Look = "parameters" | "source";
const LOOK_KEY = "wright.tool_look";

/** How it was looked at last time: who reads the JSON reads it for every tool. */
function lastLook(): Look {
  try {
    return window.localStorage.getItem(LOOK_KEY) === "source" ? "source" : "parameters";
  } catch {
    return "parameters";
  }
}

/** What the model is told about a tool: its description with the parameters in a list, or all of it as it is sent. */
export function ToolTold({ name, projectId }: { name: string; projectId: string | null }) {
  const tr = useT();
  const [look, setLook] = useState(lastLook);
  const { value: text, error } = useLoaded(`${projectId}/${name}`, () => api.toolText(projectId, name));
  if (!text) return <p className="hint" role={error ? "alert" : "status"}>{error || tr("web.panel.loading")}</p>;
  const choose = (next: Look) => {
    setLook(next);
    try {
      window.localStorage.setItem(LOOK_KEY, next);
    } catch {
      // Storage can be blocked; it still changed here.
    }
  };
  return <div className="tool-told">
    <header><h4>{tr("web.tools.told")}</h4>
      {look === "source" && <CopySource text={sourceOf(text)} />}
      <SegmentedControl value={look} onChange={choose} ariaLabel={tr("web.tools.told")} options={[
        { value: "parameters", label: tr("web.tools.parameters") }, { value: "source", label: tr("web.tools.source") },
      ]} /></header>
    {text.on_demand && <p className="hint">{tr("web.tools.told_later")}</p>}
    {look === "source" ? <ContentBody text={sourceOf(text)} /> : <>
      <p className="tool-words">{text.description}</p>
      <ToolParameters schema={text.parameters} />
    </>}
  </div>;
}

const sourceOf = ({ name, description, parameters }: ToolText) =>
  JSON.stringify({ name, description, parameters }, null, 2);

function CopySource({ text }: { text: string }) {
  const tr = useT();
  const { copied, copy } = useCopyFeedback();
  const label = tr(copied ? "web.copied" : "web.copy");
  return <button type="button" className="icon-button" aria-label={label} data-tip={label}
    onClick={() => { void copy(text); }}><Icon name={copied ? "check" : "copy"} size={13} /></button>;
}
