import { useRef } from "react";
import { FileArrowDown, Plus } from "@phosphor-icons/react";
import type { Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { CapabilityPage } from "../panels/capability";
import { WorkIcon } from "./WorkIcon";
import { WorkMenu } from "./WorkMenu";
import type { WorksHost } from "./worksEntries";

const MOST_HELPERS = 4;

/** Whom a preset can call on. */
function Helpers({ works }: { works: Work[] }) {
  const tr = useT();
  if (!works.length) return null;
  const label = tr("web.works.calls_on", { names: works.map(({ name }) => name).join(tr("web.works.blocks_join")) });
  return <span className="work-helpers" role="img" aria-label={label} data-tip={label}>
    {works.slice(0, MOST_HELPERS).map((work) => <WorkIcon key={work.id} work={work} />)}
    {works.length > MOST_HELPERS && <small>+{works.length - MOST_HELPERS}</small>}
  </span>;
}

/** Every work: the one that new conversations use, those that come with Wright, and the user's own. */
export function WorksPage({ works, onStart, onEdit, onNew, onImport, onError }: Omit<WorksHost, "works" | "onManage"> & {
  works: Works; onError: (error: unknown) => void;
}) {
  const tr = useT();
  const picker = useRef<HTMLInputElement>(null);
  const actions = onNew && <>
    <button type="button" className="button" onClick={() => picker.current?.click()}>
      <FileArrowDown size={14} />{tr("web.work.import")}</button>
    <button type="button" className="button primary" onClick={onNew}><Plus size={14} />{tr("web.work.new")}</button>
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
          <Helpers works={works.works.filter(({ id }) => work.works.includes(id))} />
          <WorkMenu work={work} works={works} onStart={onStart} onEdit={onEdit} onError={onError} />
        </span>
      </li>)}
    </ul>
  </CapabilityPage>;
}
