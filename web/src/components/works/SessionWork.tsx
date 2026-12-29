import { useT } from "../../i18n";
import type { Work } from "../../types";
import { DEFAULT_WORK } from "../../app/useWorks";
import { WorkIcon } from "./WorkIcon";

/** Beside the title of a conversation: the work that answers, one click from the workbench. */
export function SessionWork({ work, onEdit }: { work?: Work; onEdit?: (id: string) => void }) {
  const tr = useT();
  if (!work || work.id === DEFAULT_WORK) return null;
  return <button type="button" className="session-work" onClick={() => onEdit?.(work.id)} disabled={!onEdit}
    aria-label={tr("web.work.edit_named", { name: work.name })} data-tip={onEdit && tr("web.work.edit")}>
    <WorkIcon work={work} /><span>{work.name}</span>
  </button>;
}
