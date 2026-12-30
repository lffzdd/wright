import type { CSSProperties } from "react";
import { Icon } from "../../ui/Icon";
import { useT } from "../../../i18n";
import type { RuntimeSetting } from "../../../types";
import { SettingRow, type ControlProps, type FieldContext } from "./fields";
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
  label, stored, disabled, apply, min, max, step, fallback, unit, say, onPreview,
}: ControlProps & {
  min: number; max: number; step: number; fallback: number; unit?: "px" | "%"; say?: (value: number) => string; onPreview?: (value: number) => void;
}) {
  const current = Number(stored ?? fallback);
  const [value, setValue] = useDraft(current);
  const save = () => { if (value !== current) apply(String(value)); };
  return <>
    <input type="range" className="rng" aria-label={label} value={value} min={min} max={max} step={step}
      aria-valuetext={say?.(value)} style={{ "--p": `${(value - min) / (max - min) * 100}%` } as CSSProperties}
      disabled={disabled} onChange={(event) => {
        const next = Number(event.target.value);
        setValue(next);
        onPreview?.(next);
      }} onBlur={save}
      onPointerUp={save} onKeyUp={(event) => {
        if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) save();
      }} />
    <output className="rng-v">{say ? say(value) : `${value}${unit ?? ""}`}</output>
  </>;
}

/** Message size slider with Loom's live `.fs-prev` sample below the row. */
export function MessageSizeSetting({ item, ctx }: { item: RuntimeSetting; ctx: FieldContext }) {
  const tr = useT();
  const fallback = Number(item.value ?? 14);
  const [preview, setPreview] = useDraft(fallback);
  return <SettingRow item={item} ctx={ctx} control={(props) =>
    <RangeControl {...props} min={12} max={18} step={1} unit="px" fallback={fallback} onPreview={setPreview} />}>
    <div className="fs-prev" style={{ "--msg-fs": `${preview}px` } as CSSProperties}>
      {tr("web.settings.message_size_preview_before")}<code>refreshToken()</code>
      {tr("web.settings.message_size_preview_after")}
    </div>
  </SettingRow>;
}
