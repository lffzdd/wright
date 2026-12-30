import { useRef } from "react";
import { FileArrowDown, Plus, SlidersHorizontal } from "@phosphor-icons/react";
import { DEFAULT_WORK } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import type { Entry, SectionContext } from "../panels/settings/entries";
import { WorkIcon } from "./WorkIcon";

/** The saved combinations, and what can be done with them. */
export type WorksHost = {
  works: Work[];
  onStart: (id: string) => void;
  /** Missing where nothing can be put together, such as on a phone. */
  onEdit?: (id: string) => void;
  onNew?: () => void;
  onImport?: (file: File) => Promise<void>;
};

export function worksEntries({ tr, works }: SectionContext): Entry[] {
  const saved = (works?.works ?? []).filter(({ id }) => id !== DEFAULT_WORK);
  return saved.map((work) => ({
    id: `work-${work.id}`, terms: `${tr("web.works")} ${work.name} ${work.description}`,
    node: <div className="setting-row work-entry">
      <WorkIcon work={work} size="medium" />
      <span className="work-entry-text"><b>{work.name}</b><small>{work.description}</small></span>
      {works?.onEdit && <button type="button" className="icon-button" onClick={() => works.onEdit?.(work.id)}
        aria-label={tr("web.work.edit_named", { name: work.name })} data-tip={tr("web.work.edit")}>
        <SlidersHorizontal size={14} /></button>}
      <button type="button" className="button" aria-label={`${tr("web.work.use")}: ${work.name}`}
        onClick={() => works?.onStart(work.id)}>{tr("web.work.use")}</button>
    </div>,
  }));
}

/** Beside the title: a new one, or one from a file. */
export function WorksControl({ onNew, onImport }: Pick<WorksHost, "onNew" | "onImport">) {
  const tr = useT();
  const picker = useRef<HTMLInputElement>(null);
  if (!onNew) return null;
  return <span className="works-control">
    <button type="button" className="button" onClick={() => picker.current?.click()}>
      <FileArrowDown size={14} />{tr("web.work.import")}</button>
    <button type="button" className="button" onClick={onNew}><Plus size={14} />{tr("web.work.new")}</button>
    <input ref={picker} type="file" accept=".md,text/markdown" hidden onChange={(event) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (file) void onImport?.(file);
    }} />
  </span>;
}
