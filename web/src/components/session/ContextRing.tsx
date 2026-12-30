import { useT } from "../../i18n";
import type { ContextBreakdown } from "../../types";
import { MenuButton } from "../ui/Menu";
import { useCarried } from "./carried";

export const compactTokens = (value: number | null | undefined) => {
  if (typeof value !== "number") return "unknown";
  return value >= 1_000 ? `${(value / 1_000).toFixed(value >= 100_000 ? 0 : 1)}k` : String(value);
};

/** Circumference of restored's r=15 ring (2π·15). */
const RING = 94.25;

/**
 * Restored's hollow progress ring. Progress is an inline stroke offset — CSS
 * `stroke-dashoffset` would override an SVG attribute and freeze the ring empty.
 * Native `title` clips at the composer corner, so the usage line is a hover tip.
 * A click says in plain words what the last request took along, and why.
 */
export function ContextRing({ breakdown, onDetails }: {
  breakdown: ContextBreakdown;
  /** Opens every item with its content. */
  onDetails?: () => void;
}) {
  const tr = useT();
  const total = breakdown.calibrated_used ?? breakdown.used ?? breakdown.total ?? 0;
  const { limit } = breakdown;
  const carried = useCarried(breakdown, onDetails);
  const percent = limit ? Math.min(100, Math.round((total / limit) * 100)) : 0;
  let tone = "";
  if (percent >= 90) tone = "full";
  else if (percent >= 70) tone = "warn";
  const used = { used: compactTokens(total), limit: compactTokens(limit) };
  const label = tr("web.context_usage", { ...used, percent });
  const title = tr("web.context_ring_title", used);
  const meter = {
    role: "meter" as const,
    "aria-valuemin": 0,
    "aria-valuemax": 100,
    "aria-valuenow": percent,
    "aria-label": label,
  };
  return <MenuButton className={`ctx-ring context-ring context-ring-button ${tone}`.trim()} label={title} wide
    menuClass="carried" header={tr("web.carried.title", { used: used.used, percent })} items={carried}>
    <span className="context-ring-meter" {...meter}>
      <svg viewBox="0 0 36 36" width="18" height="18" aria-hidden="true">
        <circle className="ring-bg context-ring-track" cx="18" cy="18" r="15" />
        <circle className="ring-fg context-ring-fill" cx="18" cy="18" r="15"
          style={{ strokeDashoffset: RING * (1 - percent / 100) }} />
      </svg>
      {tone ? <span className="ctx-pct" aria-hidden="true">{percent}%</span> : null}
      <span className="ctx-ring-tip" role="tooltip">{title}</span>
    </span>
  </MenuButton>;
}
