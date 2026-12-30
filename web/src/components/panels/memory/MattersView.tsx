import { useState } from "react";
import { ArrowCounterClockwise, CaretDown, CaretRight, Check, DotsThree, PencilSimple } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { MenuButton } from "../../ui/Menu";
import { SpaceIcon } from "./FactCard";
import { matches, relativeTime, spaceName } from "./labels";
import { matterMenu, setMatterStatus } from "./matterActions";
import { MatterEditor } from "./MatterEditor";
import type { Matter, RunAction, Space } from "./types";

type Shared = { projectId: string; spaces: Space[]; run: RunAction; onOpen: (id: string) => void };

/** What the user has under way. What is finished or was put away stays folded below. */
export function MattersView({ matters, query, ...shared }: Shared & { matters: Matter[]; query: string }) {
  const tr = useT();
  const found = matters.filter((item) => matches(query, item.title, item.progress, item.next_step));
  const having = (status: Matter["status"]) => found.filter((item) => item.status === status);
  const open = having("open");
  const searching = Boolean(query.trim());
  return <div className="mem-view" role="tabpanel">
    {!(searching ? found : open).length && <div className="mem-empty">
      <p className="mem-empty-title">{tr(searching ? "web.memory.empty.no_match" : "web.memory.empty.matters")}</p>
      {!searching && <p className="hint">{tr("web.memory.empty.matters_hint")}</p>}
    </div>}
    {open.length > 0 && <ul className="mem-list">{open.map((item) => <MatterCard key={item.id} matter={item} {...shared} />)}</ul>}
    {(["put_away", "done"] as const).map((status) => <Folded key={`${status} ${searching}`}
      title={tr(`web.memory.matter.${status}_count`, { count: having(status).length })}
      matters={having(status)} initiallyOpen={searching} {...shared} />)}
  </div>;
}

type FoldedProps = Shared & { title: string; matters: Matter[]; initiallyOpen: boolean };

function Folded({ title, matters, initiallyOpen, ...shared }: FoldedProps) {
  const [open, setOpen] = useState(initiallyOpen);
  if (!matters.length) return null;
  return <section className="mem-history">
    <button type="button" className="mem-disclosure" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? <CaretDown size={12} /> : <CaretRight size={12} />}{title}
    </button>
    {open && <ul className="mem-list muted">{matters.map((item) => <MatterCard key={item.id} matter={item} {...shared} />)}</ul>}
  </section>;
}

function MatterCard({ matter, projectId, spaces, run, onOpen }: Shared & { matter: Matter }) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  if (editing) return <li className="mem-item open"><MatterEditor projectId={projectId} matter={matter} run={run} onClose={() => setEditing(false)} /></li>;
  const open = matter.status === "open";
  const turn = tr(`web.memory.matter.${open ? "finish" : "reopen"}`);
  return <li className="mem-item">
    <div className="mem-item-head">
      <button type="button" className="mem-item-body" onClick={() => onOpen(matter.id)}>
        <p className={`mem-item-text mem-matter-title${matter.status === "done" ? " struck" : ""}`}>{matter.title}</p>
        {matter.progress && <p className="mem-matter-line">{matter.progress}</p>}
        {matter.next_step && <p className="mem-matter-line"><b>{tr("web.memory.field.next_step")}</b>{matter.next_step}</p>}
        <div className="mem-item-meta">
          <span className="mem-meta-item"><SpaceIcon spaceId={matter.space_id} />{spaceName(tr, matter.space_id, spaces)}</span>
          <span>{relativeTime(tr, matter.updated_at)}</span>
        </div>
      </button>
      <div className="mem-item-actions">
        <button type="button" className="icon-button" aria-label={turn} data-tip={turn}
          onClick={() => setMatterStatus(projectId, matter, open ? "done" : "open", run)}>
          {open ? <Check size={14} /> : <ArrowCounterClockwise size={14} />}</button>
        <button type="button" className="icon-button" aria-label={tr("web.panel.edit")} data-tip={tr("web.panel.edit")}
          onClick={() => setEditing(true)}><PencilSimple size={14} /></button>
        <MenuButton label={tr("web.panel.actions_for", { name: matter.title.slice(0, 40) })} items={matterMenu(tr, projectId, matter, run)}>
          <DotsThree size={16} weight="bold" />
        </MenuButton>
      </div>
    </div>
  </li>;
}
