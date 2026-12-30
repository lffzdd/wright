import { useT } from "../../../i18n";
import { formatTokens } from "../../../numbers";
import type { RuntimeSetting } from "../../../types";
import { promptDialog } from "../../ui/dialogs";
import { Select } from "../../ui/Select";
import type { ControlProps } from "./fields";

type AmountProps = ControlProps & { item: RuntimeSetting };

const OUTPUT_PRESETS = [8_000, 16_000, 32_000, 64_000];
const CONTEXT_PRESETS = [200_000, 400_000, 1_000_000];
/** What the server keeps to when nothing is picked (AUTO_CONTEXT_LIMIT). */
const CONTEXT_AUTO = 400_000;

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

/** How much of the window a conversation may fill; automatic says what that comes to for the main model. */
export function ContextAmount({ window, ...props }: AmountProps & { window?: number | null }) {
  const tr = useT();
  const automatic = window
    ? tr("web.models.context_auto_now", { count: formatTokens(Math.min(window, CONTEXT_AUTO)) })
    : tr("web.models.context_auto");
  return <TokenAmount {...props} presets={CONTEXT_PRESETS} automatic={automatic}
    custom={tr("web.models.context_custom")} hint={tr("web.models.context_custom_hint")} />;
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
