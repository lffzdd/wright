import { useState } from "react";
import { useT } from "../../../i18n";
import { MarkdownContent } from "../../code/Markdown";
import { deleteCommitment, updateCommitment } from "./commitmentActions";
import { DetailPage } from "./DetailPage";
import { DueForm } from "./DueForm";
import { dueState, label, shortDate, spaceName } from "./labels";
import type { Commitment, MemorySnapshot, RunAction } from "./types";

export function CommitmentDetail({ projectId, item, data, run, onBack }: {
  projectId: string; item: Commitment; data: MemorySnapshot; run: RunAction; onBack: () => void;
}) {
  const tr = useT();
  const [rescheduling, setRescheduling] = useState(false);
  const isOpen = item.status === "open";
  const due = dueState(tr, item.due);
  return <DetailPage kind="commitments" id={item.id} projectId={projectId} data={data} run={run} onBack={onBack} actions={<>
    <button type="button" className="button"
      onClick={() => { void updateCommitment(projectId, item, { status: isOpen ? "done" : "open" }, run); }}>
      {tr(`web.memory.commitment.${isOpen ? "done" : "reopen"}`)}</button>
    <button type="button" className="button" onClick={() => { void deleteCommitment(tr, projectId, item, run); }}>{tr("web.panel.delete")}</button>
  </>}>
    <div className="mem-words"><MarkdownContent content={item.content} /></div>
    <dl className="mem-facts">
      <dt>{tr("web.memory.field.status")}</dt><dd>{label(tr, "web.memory.status", item.status)}</dd>
      <dt>{tr("web.memory.commitment.due")}</dt>
      <dd>{rescheduling && <DueForm projectId={projectId} item={item} run={run}
        onClose={() => setRescheduling(false)} />}
        {!rescheduling && <><span className={isOpen && due ? `mem-due ${due.tone}` : ""}>{due?.text ?? tr("web.memory.commitment.no_due")}</span>
        {isOpen && <button type="button" className="text-button" onClick={() => setRescheduling(true)}>{tr("web.memory.commitment.reschedule")}</button>}
      </>}</dd>
      <dt>{tr("web.memory.detail.where")}</dt><dd>{spaceName(tr, item.space_id, data.spaces)}</dd>
      <dt>{tr("web.memory.fact.timeline")}</dt>
      <dd>{tr("web.memory.fact.created", { time: shortDate(item.created_at) })}
        {item.updated_at !== item.created_at && <span className="mem-dim">{tr("web.memory.fact.updated", { time: shortDate(item.updated_at) })}</span>}</dd>
    </dl>
  </DetailPage>;
}
