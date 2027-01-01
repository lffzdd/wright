import type { CSSProperties } from "react";
import { Icon } from "../../ui/Icon";
import { useT } from "../../../i18n";
import type { ControlProps } from "./fields";
import { useDraft } from "./useDraft";

const ACCENTS = ["indigo", "blue", "teal", "orange", "rose", "graphite"] as const;

export function AccentSwatches({ label, stored, disabled, apply, effective = "indigo" }: ControlProps & { effective?: string }) {
  const tr = useT();
  return <div className="swatches" role="radiogroup" aria-label={label}>
    {ACCENTS.map((accent) => {
      const selected = (stored ?? effective) === accent;
      const name = tr(`web.setting.choice.ui.accent.${accent}`);
      return <button key={accent} type="button" className={`swatch ${accent}`} role="radio" aria-checked={selected}
        disabled={disabled} title={name} aria-label={name} onClick={() => { if (!selected) apply(accent); }}>
        <Icon name="check" size={13} strokeWidth={3} />
      </button>;
    })}
  </div>;
}

export function RangeControl({
  label, stored, disabled, apply, min, max, step, fallback, unit, say, mark, onPreview,
}: ControlProps & {
  min: number; max: number; step: number; fallback: number; unit?: "px" | "%"; say?: (value: number) => string;
  /** A value to show on the track, such as the default. */
  mark?: number; onPreview?: (value: number) => void;
}) {
  const current = Number(stored ?? fallback);
  const [value, setValue] = useDraft(current);
  const save = () => { if (value !== current) apply(String(value)); };
  const share = (at: number) => (at - min) / (max - min);
  const range = <input type="range" className="rng" aria-label={label} value={value} min={min} max={max} step={step}
      aria-valuetext={say?.(value)} style={{ "--p": `${share(value) * 100}%` } as CSSProperties}
      disabled={disabled} onChange={(event) => {
        const next = Number(event.target.value);
        setValue(next);
        onPreview?.(next);
      }} onBlur={save}
      onPointerUp={save} onKeyUp={(event) => {
        if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) save();
      }} />;
  return <>
    {mark === undefined ? range
      : <span className="rng-marked" style={{ "--at": share(mark) } as CSSProperties}>{range}</span>}
    <output className="rng-v">{say ? say(value) : `${value}${unit ?? ""}`}</output>
  </>;
}
