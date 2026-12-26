import { CaretRight } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { Icon } from "../ui/Icon";
import { TAB_ICONS, type InspectorTab } from "./InspectorHead";

/** How full the context is, by the figure the Context panel shows; null when it is not known. */
function contextShare({ context_breakdown: breakdown, usage }: ViewState): string | null {
  const limit = breakdown?.limit ?? usage.context_limit;
  // The reply reserve is room kept free, not context in use.
  const used = breakdown?.calibrated_used ?? breakdown?.used ?? breakdown?.total ?? usage.context_tokens;
  if (!limit || typeof used !== "number") return null;
  const percent = Math.min(100, Math.round((used / limit) * 100));
  return percent === 0 && used > 0 ? "<1" : String(percent);
}

function StatusRow({ tab, value, alert = false, onTab }: {
  tab: InspectorTab; value: string; alert?: boolean; onTab: (tab: InspectorTab) => void;
}) {
  const tr = useT();
  return <button type="button" className={`panel-card-head${alert ? " alert" : ""}`} data-panel={tab}
    onClick={() => onTab(tab)}>
    <Icon name={TAB_ICONS[tab]} size={15} />
    <h3>{tr(`web.tab.${tab}`)}</h3>
    <small>{value}</small>
    <CaretRight size={12} weight="bold" aria-hidden="true" />
  </button>;
}

/** What the session runs with: how full its context is and what it may do. Each row opens its panel. */
export function StatusCard({ state, onTab }: { state: ViewState; onTab: (tab: InspectorTab) => void }) {
  const tr = useT();
  const share = contextShare(state);
  const mode = state.session.permission_mode ?? "default";
  const modeKey = `web.perm_short.${mode}`;
  const modeLabel = tr(modeKey) === modeKey ? mode : tr(modeKey);
  const place = tr(state.session.execution_mode === "host" ? "web.overview.host" : "web.overview.sandbox");
  // A question to the person waits too, but it is not a permission.
  const waiting = state.pending_interactions.filter((item) => item.kind === "permission").length;
  return <section className="activity-card panel-card status-card" aria-label={tr("web.overview.status")}>
    <StatusRow tab="context" onTab={onTab}
      value={share === null ? "—" : tr("web.overview.context_used", { percent: share })} />
    <StatusRow tab="permissions" onTab={onTab} alert={waiting > 0}
      value={waiting ? tr("web.overview.waiting", { count: waiting }) : `${modeLabel} · ${place}`} />
  </section>;
}
