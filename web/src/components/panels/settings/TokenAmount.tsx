import { useMemo } from "react";
import { useT } from "../../../i18n";
import { formatTokens } from "../../../numbers";
import type { RuntimeSetting } from "../../../types";
import { promptDialog } from "../../ui/dialogs";
import { Select } from "../../ui/Select";
import { RangeControl } from "./AppearanceControls";
import type { ControlProps } from "./fields";

type AmountProps = ControlProps & { item: RuntimeSetting };

const OUTPUT_PRESETS = [8_000, 16_000, 32_000, 64_000];
/** What the server keeps to when nothing is picked (AUTO_CONTEXT_LIMIT). */
const CONTEXT_AUTO = 400_000;
/** For a model whose window is not known. */
const UNKNOWN_WINDOW = 1_000_000;

/** "300k", "1.5M" and "300000" in tokens; anything else stays as typed, for the server to refuse. */
export function parseTokens(text: string): number | string {
  const clean = text.trim().replace(/[_,\s]/g, "");
  const match = /^(\d+(?:\.\d+)?)([km]?)$/i.exec(clean);
  if (!match) return text.trim();
  const unit = { "": 1, k: 1_000, m: 1_000_000 }[match[2].toLowerCase()] ?? 1;
  return Math.round(Number(match[1]) * unit);
}

/** How long a reply may get. */
export function OutputLimit(props: AmountProps) {
  const tr = useT();
  return <TokenAmount {...props} presets={OUTPUT_PRESETS} automatic={tr("web.setting.choice.llm.reasoning_effort.default")}
    custom={tr("web.models.output_custom")} hint={tr("web.models.output_custom_hint")} />;
}

/** The lengths on offer up to the window: round numbers, and the window itself at the end. */
export function contextStops(window: number): number[] {
  const step = window > 500_000 ? 50_000 : 10_000;
  const count = Math.ceil(window / step) - 1;
  const round = Array.from({ length: count }, (_, index) => (index + 1) * step);
  return [...round.filter((value) => value >= 20_000), window];
}

/** How long a conversation may get, up to the window of the main model. Untouched, it follows that model. */
export function ContextLength({ item, window, label, disabled, apply }: AmountProps & { window?: number | null }) {
  const tr = useT();
  const stops = useMemo(() => contextStops(window || UNKNOWN_WINDOW), [window]);
  const nearest = (count: number) => {
    const at = stops.findIndex((stop) => stop >= count);
    return at < 0 ? stops.length - 1 : at;
  };
  const chosen = Number(item.value);
  const automatic = window ? tr("web.models.context_auto_now", { count: formatTokens(Math.min(window, CONTEXT_AUTO)) })
    : tr("web.models.context_auto");
  const saved = nearest(chosen || CONTEXT_AUTO);
  const say = (at: number) => {
    if (at !== saved) return formatTokens(stops[at]);
    return chosen ? formatTokens(window ? Math.min(chosen, window) : chosen) : automatic;
  };
  return <>
    {chosen > 0 && !disabled && <button type="button" className="text-button" onClick={() => apply(null)}>
      {tr("web.models.context_auto")}</button>}
    <RangeControl label={label} stored={saved} disabled={disabled} fallback={saved}
      min={0} max={stops.length - 1} step={1} actions={[]} say={say} apply={(at) => apply(stops[Number(at)])} />
  </>;
}

function TokenAmount({ item, label, disabled, apply, presets, automatic, custom, hint }: AmountProps & {
  presets: number[]; automatic: string; custom: string; hint: string;
}) {
  const tr = useT();
  const amount = Number(item.value);
  const named = (count: number) => tr("web.models.output_tokens", { count: formatTokens(count) });
  const options = [
    { value: "0", label: automatic },
    ...presets.map((value) => ({ value: String(value), label: named(value) })),
  ];
  const ask = async () => {
    const value = await promptDialog({ title: custom, message: hint, initial: amount ? String(amount) : "" });
    if (value === null) return;
    const tokens = parseTokens(value);
    apply(tokens === 0 || tokens === "" ? null : tokens);
  };
  return <Select className="field-select" ariaLabel={label} disabled={disabled} value={String(amount)}
    align="end" matchWidth
    valueLabel={options.find(({ value }) => value === String(amount))?.label ?? named(amount)}
    options={options} onChange={(value) => apply(value === "0" ? null : Number(value))}
    actions={["separator", { label: custom, onSelect: () => { ask().catch(() => undefined); } }]} />;
}
