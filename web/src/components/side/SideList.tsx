import { useT } from "../../i18n";
import type { SideSummary } from "../../types";
import { ActivityCard, ActivityRow } from "../inspector/OverviewActivity";
import { shortTime } from "../inspector/TaskOverview";

const isBusy = (side: SideSummary) => side.execution !== "idle";

function toneOf(side: SideSummary) {
  if (side.pending_interactions) return "warn";
  return isBusy(side) ? "running" : "ok";
}

/** The side conversations in the overview, also those whose tab was closed. */
export function SideList({ sides, onOpen, onDelete }: {
  sides: SideSummary[]; onOpen: (sideId: string) => void; onDelete: (sideId: string) => void;
}) {
  const tr = useT();
  if (!sides.length) return null;
  const statusOf = (side: SideSummary) => {
    if (side.pending_interactions) return tr("web.subagent.status.waiting");
    if (isBusy(side)) return tr("web.aside.thinking");
    const saved = Date.parse(side.talked_at);
    return Number.isNaN(saved) ? "" : shortTime(saved / 1000);
  };
  return <ActivityCard icon="chat" label={tr("web.tab.aside")} count={sides.length} running={sides.filter(isBusy).length}>
    {sides.map((side) => {
      const title = side.title || tr("web.tab.aside");
      return <ActivityRow key={side.session_id} tone={toneOf(side)} mark={isBusy(side) ? undefined : "chat"}
        status={statusOf(side)} title={title} onClick={() => onOpen(side.session_id)}
        onDelete={() => onDelete(side.session_id)}>{title}</ActivityRow>;
    })}
  </ActivityCard>;
}
