import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import { RunSwitch } from "./RunSwitch";
import { WorkIcon } from "./WorkIcon";

/** Beside the title of a conversation: the work that answers, one click from the workbench, and which run it is. */
export function SessionWork({ work, onEdit, runs }: {
  work?: Work; onEdit?: (id: string) => void; runs: ScheduledRuns;
}) {
  const tr = useT();
  return <>
    {work && work.id !== DEFAULT_WORK && <button type="button" className="session-work"
      onClick={() => onEdit?.(work.id)} disabled={!onEdit}
      aria-label={tr("web.work.edit_named", { name: work.name })} data-tip={onEdit && tr("web.work.edit")}>
      <WorkIcon work={work} /><span>{work.name}</span>
    </button>}
    <RunSwitch runs={runs} />
  </>;
}
