import { useState } from "react";
import { CalendarBlank, CaretDown, CaretRight, Check, DotsThree } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { MenuButton } from "../../ui/Menu";
import { CommitmentComposer } from "./CommitmentComposer";
import { commitmentMenu, updateCommitment } from "./commitmentActions";
import { DueForm } from "./DueForm";
import { dueState, label, matches, plainText, relativeTime } from "./labels";
import type { Commitment, RunAction } from "./types";

export function CommitmentsView({ projectId, commitments, query, composing, onCloseComposer, onOpen, run }: {
  projectId: string;
  commitments: Commitment[];
  query: string;
  composing: boolean;
  onCloseComposer: () => void;
  onOpen: (id: string) => void;
  run: RunAction;
}) {
  const tr = useT();
  const [showClosed, setShowClosed] = useState(false);
  const visible = commitments.filter((item) => matches(query, item.content));
  const open = visible.filter((item) => item.status === "open").sort((a, b) => {
    const left = dueState(tr, a.due)?.days ?? Infinity;
    const right = dueState(tr, b.due)?.days ?? Infinity;
    return left - right;
  });
  const closed = visible.filter((item) => item.status !== "open");
  return <div className="mem-view" role="tabpanel">
    {composing && <CommitmentComposer projectId={projectId} run={run} onClose={onCloseComposer} />}
    {open.length ? <ul className="mem-list">
      {open.map((item) => <CommitmentItem key={item.id} projectId={projectId} item={item} run={run}
        onOpen={() => onOpen(item.id)} />)}
    </ul> : !composing && <div className="mem-empty">
      <p className="mem-empty-title">{query.trim() ? tr("web.memory.empty.no_match") : tr("web.memory.empty.commitments")}</p>
    </div>}
    {closed.length > 0 && <section className="mem-history">
      <button type="button" className="mem-disclosure" aria-expanded={showClosed} onClick={() => setShowClosed(!showClosed)}>
        {showClosed ? <CaretDown size={12} /> : <CaretRight size={12} />}
        {tr("web.memory.commitments.closed", { count: closed.length })}
      </button>
      {showClosed && <ul className="mem-list muted">
        {closed.map((item) => <CommitmentItem key={item.id} projectId={projectId} item={item} run={run}
        onOpen={() => onOpen(item.id)} />)}
      </ul>}
    </section>}
  </div>;
}

function CommitmentItem({ projectId, item, run, onOpen }: {
  projectId: string; item: Commitment; run: RunAction; onOpen: () => void;
}) {
  const tr = useT();
  const [rescheduling, setRescheduling] = useState(false);
  const isOpen = item.status === "open";
  const state = dueState(tr, item.due);
  return <li className="mem-item">
    <div className="mem-item-head">
      <CommitmentCheck projectId={projectId} item={item} run={run} />
      <button type="button" className="mem-item-body" onClick={onOpen}>
        <p className={`mem-item-text${isOpen ? "" : " struck"}`}>{plainText(item.content)}</p>
        <div className="mem-item-meta">
          {isOpen && state && <span className={`mem-due ${state.tone}`}><CalendarBlank size={12} />{state.text}</span>}
          {isOpen && !state && <span>{tr("web.memory.commitment.no_due")}</span>}
          {!isOpen && <span>{label(tr, "web.memory.status", item.status)}</span>}
          <span>{relativeTime(tr, isOpen ? item.created_at : item.updated_at)}</span>
        </div>
      </button>
      <div className="mem-item-actions">
        <MenuButton label={tr("web.panel.actions_for", { name: item.content.slice(0, 40) })}
          items={commitmentMenu(tr, projectId, item, run, () => setRescheduling(true))}><DotsThree size={16} weight="bold" /></MenuButton>
      </div>
    </div>
    {rescheduling && <DueForm projectId={projectId} item={item} run={run} onClose={() => setRescheduling(false)} />}
  </li>;
}

/** The circle that marks a commitment done; a closed one only shows how it ended. */
export function CommitmentCheck({ projectId, item, run }: { projectId: string; item: Commitment; run: RunAction }) {
  const tr = useT();
  if (item.status !== "open") {
    return <span className={`mem-check-button closed ${item.status}`} aria-hidden="true">
      {item.status === "done" && <Check size={11} weight="bold" />}</span>;
  }
  return <button type="button" className="mem-check-button" aria-label={tr("web.memory.commitment.done")} data-tip={tr("web.memory.commitment.done")}
    onClick={() => { void updateCommitment(projectId, item, { status: "done" }, run); }}><Check size={11} weight="bold" /></button>;
}
