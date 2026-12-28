import { Plus } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { WorkIcon } from "./WorkIcon";

/** The very first screen: which work to begin with. */
export function WorkPicker({ works, onStart, onNew }: {
  works: Work[]; onStart: (id: string) => void; onNew?: () => void;
}) {
  const tr = useT();
  return <>
    <h1 className="welcome-title">{tr("web.work.pick")}</h1>
    <p className="hint">{tr("web.work.pick_help")}</p>
    <div className="work-picker">
      {works.map((work) => <button type="button" key={work.id} onClick={() => onStart(work.id)}>
        <WorkIcon work={work} size="medium" /><span><b>{work.name}</b><small>{work.description}</small></span>
      </button>)}
      {onNew && <button type="button" className="own" onClick={onNew}>
        <span className="work-icon medium" aria-hidden="true"><Plus size={18} /></span>
        <span><b>{tr("web.work.new")}</b><small>{tr("web.work.pick_own")}</small></span>
      </button>}
    </div>
  </>;
}
