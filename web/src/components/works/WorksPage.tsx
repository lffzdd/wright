import { useRef } from "react";
import { FileArrowDown, Plus } from "@phosphor-icons/react";
import type { Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import { CapabilityPage } from "../panels/capability";
import { WorkIcon } from "./WorkIcon";
import { WorkMenu } from "./WorkMenu";
import type { WorksHost } from "./worksEntries";

/** Every work: the one that new conversations use, those that come with Wright, and the user's own. */
export function WorksPage({ works, onStart, onEdit, onNew, onImport, onError }: Omit<WorksHost, "works" | "onManage"> & {
  works: Works; onError: (error: unknown) => void;
}) {
  const tr = useT();
  const picker = useRef<HTMLInputElement>(null);
  const actions = onNew && <>
    <button type="button" className="button" onClick={() => picker.current?.click()}>
      <FileArrowDown size={14} />{tr("web.work.import")}</button>
    <button type="button" className="button" onClick={onNew}><Plus size={14} />{tr("web.work.new")}</button>
    <input ref={picker} type="file" accept=".md,text/markdown" hidden onChange={(event) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (file) void onImport?.(file);
    }} />
  </>;
  return <CapabilityPage id="works-page" title={tr("web.works")} subtitle={tr("web.works.intro")} actions={actions}>
    <ul className="work-list">
      {works.works.map((work) => <li key={work.id}>
        <WorkIcon work={work} size="medium" />
        <span className="work-entry-text">
          <button type="button" onClick={() => onEdit?.(work.id)} aria-label={tr("web.work.edit_named", { name: work.name })}>
            {work.name}</button>
          <small>{work.description
            || work.blocks?.map((id) => tr(`web.block.${id}`)).join(tr("web.works.blocks_join"))}</small>
        </span>
        <span className="work-list-side">
          <button type="button" className="button" aria-label={`${tr("web.work.use")}: ${work.name}`}
            onClick={() => onStart(work.id)}>{tr("web.work.use")}</button>
          <WorkMenu work={work} works={works} onEdit={onEdit} onError={onError} />
        </span>
      </li>)}
    </ul>
  </CapabilityPage>;
}
