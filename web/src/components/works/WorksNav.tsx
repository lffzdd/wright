import { useRef } from "react";
import { FileArrowDown, Plus, SlidersHorizontal } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { MenuButton } from "../ui/Menu";
import { WorkIcon } from "./WorkIcon";

/** The works at the top of the sidebar: one click starts a conversation, the button beside it opens the workbench. */
export function WorksNav({ works, current, onStart, onEdit, onNew, onImport }: {
  works: Work[];
  /** The work whose front or workbench shows; empty while a conversation does. */
  current: string;
  onStart: (id: string) => void;
  /** Missing where nothing can be put together, such as on a phone. */
  onEdit?: (id: string) => void;
  onNew?: () => void;
  onImport?: (file: File) => Promise<void>;
}) {
  const tr = useT();
  const picker = useRef<HTMLInputElement>(null);
  return <section className="sb-section works-nav" aria-label={tr("web.works")}>
    <div className="sb-group works-head"><span>{tr("web.works")}</span>
      {onNew && <MenuButton label={tr("web.work.new")} items={[
        { label: tr("web.work.new"), icon: <Plus size={14} />, onSelect: onNew },
        { label: tr("web.work.import"), icon: <FileArrowDown size={14} />, onSelect: () => picker.current?.click() },
      ]}><Plus size={13} /></MenuButton>}
      {onImport && <input ref={picker} type="file" accept=".md,text/markdown" hidden onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void onImport(file);
      }} />}
    </div>
    {works.map((work) => <div key={work.id} className={`work-row${work.id === current ? " selected" : ""}`}>
      <button type="button" className="work-start" aria-current={work.id === current ? "page" : undefined}
        title={work.description || undefined} onClick={() => onStart(work.id)}>
        <WorkIcon work={work} /><span>{work.name}</span>
      </button>
      {onEdit && <button type="button" className="icon-button work-edit" onClick={() => onEdit(work.id)}
        aria-label={tr("web.work.edit_named", { name: work.name })} data-tip={tr("web.work.edit")}>
        <SlidersHorizontal size={13} /></button>}
    </div>)}
  </section>;
}
