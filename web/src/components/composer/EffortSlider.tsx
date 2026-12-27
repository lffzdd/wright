import type { CSSProperties } from "react";
import { useT } from "../../i18n";
import type { ReasoningEffort } from "../../types";
import { useDraft } from "../panels/settings/useDraft";
import type { Effort } from "./effort";

const KEYS = ["ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"];

/** One stop per level of the model, with its own level marked. */
export function EffortSlider({ effort, pick }: { effort: Effort; pick: (effort: ReasoningEffort) => void }) {
  const tr = useT();
  const { current, levels, standard } = effort;
  // A model whose own level is not known keeps a stop for it, before the others.
  const stops: ReasoningEffort[] = standard ? levels : ["default", ...levels];
  const chosen = Math.max(0, stops.indexOf(current === "default" && standard ? standard : current));
  const [at, setAt] = useDraft(chosen);
  const save = () => { if (at !== chosen) pick(stops[at] === standard ? "default" : stops[at]); };
  const name = (level: ReasoningEffort) => (level === "default"
    ? tr("web.models.effort_default") : tr(`web.setting.choice.llm.reasoning_effort.${level}`));
  const shown = stops[at] ?? stops[0];
  let value = name(shown);
  if (shown === "default") value = tr("web.effort.unpublished");
  else if (shown === standard) value = tr("web.effort.standard", { level: value });
  const place = (index: number) => ({ "--at": index / Math.max(1, stops.length - 1) }) as CSSProperties;
  return <div className="effort-slider">
    <div className="effort-head"><span>{tr("web.setting.llm.reasoning_effort")}</span><output>{value}</output></div>
    {stops.length > 1 && <>
      <input type="range" className="rng" min={0} max={stops.length - 1} step={1} value={at}
        aria-label={tr("web.setting.llm.reasoning_effort")} aria-valuetext={value}
        style={{ "--p": `${at / (stops.length - 1) * 100}%` } as CSSProperties}
        onChange={(event) => setAt(Number(event.target.value))}
        onPointerUp={save} onBlur={save} onKeyUp={(event) => { if (KEYS.includes(event.key)) save(); }} />
      <div className="effort-stops" aria-hidden="true">{stops.map((level, index) => <span key={level} style={place(index)}
        className={`${index === at ? "on" : ""}${level === standard ? " standard" : ""}`}>{name(level)}</span>)}</div>
    </>}
  </div>;
}
