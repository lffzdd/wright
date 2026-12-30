import { useState } from "react";
import { PencilSimple } from "@phosphor-icons/react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { MarkdownContent } from "../../code/Markdown";
import { Select } from "../../ui/Select";
import { Switch } from "../capability";
import { DetailPage } from "./DetailPage";
import { alwaysTaken, canSwitchUse, confirmFact, forgetFact, setAlwaysTaken } from "./factActions";
import { FactEditor } from "./FactEditor";
import { label, relativeTime, shortDate, spaceName } from "./labels";
import type { Fact, MemorySnapshot, RunAction } from "./types";

export function FactDetail({ projectId, fact, data, run, onBack, onOpenFact, openSession }: {
  projectId: string; fact: Fact; data: MemorySnapshot; run: RunAction;
  onBack: () => void; onOpenFact: (id: string) => void; openSession?: (id: string) => void;
}) {
  const tr = useT();
  const [editing, setEditing] = useState(false);
  const active = fact.status === "active";
  const use = alwaysTaken(fact) ? "always" : "relevant";
  const next = data.facts.find((item) => item.id === fact.superseded_by);
  return <DetailPage kind="facts" id={fact.id} projectId={projectId} data={data} run={run} onBack={onBack} actions={<>
    {active && !editing && <button type="button" className="button" onClick={() => setEditing(true)}><PencilSimple size={13} />{tr("web.panel.edit")}</button>}
    <button type="button" className="button" onClick={() => { void forgetFact(tr, projectId, fact, run); }}>{tr("web.memory.fact.forget")}</button>
  </>}>
    {editing ? <FactEditor projectId={projectId} fact={fact} run={run} onClose={() => setEditing(false)} />
      : <div className="mem-words"><MarkdownContent content={fact.content} /></div>}
    {active && fact.origin === "agent_inferred" && <div className="mem-ask">
      <span>{tr("web.memory.fact.confirm_ask")}</span>
      <button type="button" className="button" onClick={() => confirmFact(projectId, fact, run)}>{tr("web.memory.fact.confirm")}</button>
    </div>}
    {next && <div className="mem-ask">
      <span>{tr("web.memory.fact.replaced")}</span>
      <button type="button" className="button" onClick={() => onOpenFact(next.id)}>{tr("web.memory.fact.open_newer")}</button>
    </div>}
    <dl className="mem-facts">
      <dt>{tr("web.memory.fact.kind")}</dt>
      <dd><span className="mem-kind" data-kind={fact.kind}>{label(tr, "web.memory.kind", fact.kind)}</span>
        <span className="mem-dim">{tr(`web.memory.kind.${fact.kind}_hint`)}</span></dd>
      {fact.why && <><dt>{tr("web.memory.fact.why")}</dt><dd>{fact.why}</dd></>}
      {active && <><dt>{tr("web.memory.fact.reaches")}</dt>
        <dd>{canSwitchUse(fact) ? <Select className="field-select mem-tier-select" ariaLabel={tr("web.memory.fact.reaches")} value={use}
          onChange={(value) => setAlwaysTaken(projectId, fact, value === "always", run)}
          options={["always", "relevant"].map((value) => ({ value, label: tr(`web.memory.use.${value}`) }))} />
          : tr(`web.memory.use.${use}`)}</dd></>}
      <dt>{tr("web.memory.detail.where")}</dt><dd>{spaceName(tr, fact.space_id, data.spaces)}</dd>
      <dt>{tr("web.memory.fact.origin")}</dt>
      <dd><span>{label(tr, "web.memory.origin", fact.origin)}</span>
        {fact.session_id && openSession && <button type="button" className="text-button"
          onClick={() => openSession(fact.session_id)}>{tr("web.memory.detail.open_session")}</button>}</dd>
      <Privacy projectId={projectId} fact={fact} run={run} />
      {fact.markers.length > 0 && <><dt>{tr("web.memory.fact.markers")}</dt>
        <dd className="mem-markers">{fact.markers.map((marker) => <code key={marker}>{marker}</code>)}</dd></>}
      {(use === "relevant" || fact.use_count > 0) && <><dt>{tr("web.memory.fact.uses")}</dt>
      <dd>{fact.use_count > 0 ? tr("web.memory.fact.used_times", { count: fact.use_count }) : tr("web.memory.fact.unused")}
        {fact.last_used_at && <span className="mem-dim">{tr("web.memory.fact.last_used", { time: relativeTime(tr, fact.last_used_at) })}</span>}</dd></>}
      <dt>{tr("web.memory.fact.timeline")}</dt>
      <dd>{tr("web.memory.fact.created", { time: shortDate(fact.created_at) })}
        {fact.updated_at !== fact.created_at && <span className="mem-dim">{tr("web.memory.fact.updated", { time: shortDate(fact.updated_at) })}</span>}</dd>
    </dl>
  </DetailPage>;
}

/** Whether it may leave this computer, for what is personal or belongs to the project. */
function Privacy({ projectId, fact, run }: { projectId: string; fact: Fact; run: RunAction }) {
  const tr = useT();
  const personal = fact.sensitivity !== "none";
  if (!personal && !fact.space_id.startsWith("repo:")) return null;
  return <>
    {personal && <><dt>{tr("web.memory.fact.sensitivity")}</dt>
      <dd><span className={`mem-flag ${fact.sensitivity}`}>{label(tr, "web.memory.sensitivity", fact.sensitivity)}</span></dd></>}
    <dt>{tr("web.memory.fact.shareable")}</dt>
    <dd><Switch compact label={tr("web.memory.fact.shareable")} checked={fact.shareable} disabled={fact.status !== "active"}
      onChange={(shareable) => { void run(() => api.updateFact(projectId, fact.id, { shareable })); }} />
      {personal && <span className="mem-dim">{tr(`web.memory.fact.egress_${fact.shareable ? "open" : "guarded"}`)}</span>}</dd>
  </>;
}
