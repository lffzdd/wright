import { useState } from "react";
import { PencilSimple } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { DetailPage } from "./DetailPage";
import { label, shortDate, spaceName } from "./labels";
import { forgetMatter, setMatterStatus } from "./matterActions";
import { MatterEditor } from "./MatterEditor";
import type { Matter, MemorySnapshot, RunAction } from "./types";

export function MatterDetail({ projectId, matter, data, run, onBack }: {
  projectId: string; matter: Matter; data: MemorySnapshot; run: RunAction; onBack: () => void;
}) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  const open = matter.status === "open";
  return <DetailPage kind="matters" id={matter.id} projectId={projectId} data={data} run={run} onBack={onBack} actions={<>
    <button type="button" className={`button${open ? " primary" : ""}`} onClick={() => setMatterStatus(projectId, matter, open ? "done" : "open", run)}>
      {tr(`web.memory.matter.${open ? "finish" : "reopen"}`)}</button>
    {!editing && <button type="button" className="button" onClick={() => setEditing(true)}><PencilSimple size={13} />{tr("web.panel.edit")}</button>}
    <button type="button" className="button" onClick={() => { void forgetMatter(tr, projectId, matter, run); }}>{tr("web.memory.fact.forget")}</button>
  </>}>
    {editing ? <MatterEditor projectId={projectId} matter={matter} run={run} onClose={() => setEditing(false)} />
      : <div className="mem-words"><p>{matter.title}</p></div>}
    <dl className="mem-facts">
      <dt>{tr("web.memory.field.status")}</dt>
      <dd><span className={`mem-status ${matter.status === "done" ? "ok" : ""}`}>{label(tr, "web.memory.status", matter.status)}</span></dd>
      {!editing && matter.progress && <><dt>{tr("web.memory.field.progress")}</dt><dd>{matter.progress}</dd></>}
      {!editing && matter.next_step && <><dt>{tr("web.memory.field.next_step")}</dt><dd>{matter.next_step}</dd></>}
      <dt>{tr("web.memory.detail.where")}</dt><dd>{spaceName(tr, matter.space_id, data.spaces)}</dd>
      <dt>{tr("web.memory.fact.timeline")}</dt>
      <dd>{tr("web.memory.fact.created", { time: shortDate(matter.created_at) })}
        {matter.updated_at !== matter.created_at && <span className="mem-dim">{tr("web.memory.matter.moved", { time: shortDate(matter.updated_at) })}</span>}</dd>
    </dl>
  </DetailPage>;
}
