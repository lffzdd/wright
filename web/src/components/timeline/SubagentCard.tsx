import { ArrowsSplit, CaretRight } from "@phosphor-icons/react";
import { useContext, useEffect, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { PermissionAudit } from "../../types";
import { ApprovalTag, approvalOf, type Approval } from "../cards/PermissionRecord";
import { Icon } from "../ui/Icon";
import { useNow } from "../ui/useNow";
import { RevealCallContext } from "./revealCall";
import { StopSubagents } from "./StopSubagent";
import { atCall, OpenSubagentContext, SubagentContext, subagentTitle, type SubagentInfo } from "./subagentIndex";
import { SubagentGlyph } from "./SubagentGlyph";
import { SubagentPreview } from "./SubagentPreview";
import {
  stopReason, subagentElapsed, subagentRunning, subagentStatus, subagentSteps, subagentTone,
  type SubagentTone,
} from "./subagentText";

/** Opens when another view asks to show this subagent, or the call that started it. */
function useRevealed(agent: SubagentInfo, callId: string, setOpen: (open: boolean) => void) {
  const reveal = useContext(RevealCallContext);
  const request = reveal?.request;
  const wanted = reveal?.agentTaskId
    ? reveal.agentTaskId === agent.task_id && !agent.past
    : Boolean(reveal?.callId) && reveal?.callId === callId;
  useEffect(() => { if (wanted) setOpen(true); }, [wanted, request, setOpen]);
}

/** How the person answered when asked to start it. */
function useSpawnApproval(callId: string) {
  const call = useContext(SubagentContext).calls?.get(callId);
  if (!call) return undefined;
  const audit = call.permission_audit ?? call.result?.permission_audit as PermissionAudit | undefined;
  return approvalOf(audit, call.approval, false);
}

/** Tool cards' own words for a state, so a subagent's card is drawn like any other step. */
const CARD_STATUS: Partial<Record<SubagentTone, string>> = { ok: "done", failed: "error" };
/** States the glyph alone says. */
const PLAIN_STATUSES = new Set(["running", "completed"]);

/** The part of a subagent's card that is there before the subagent is: icon, name, state. */
export function SubagentHead({ title, agent, task, status, tone, meta = [], approval }: {
  title: string; agent?: string; task: string; status: string; tone: SubagentTone; meta?: string[]; approval?: Approval;
}) {
  const tr = useT();
  const plain = PLAIN_STATUSES.has(status);
  return <>
    <span className="tool-ic" aria-hidden="true"><ArrowsSplit size={14} /></span>
    <span className="tool-name">{agent || tr("web.subagent.label")}</span>
    <span className="tool-arg subagent-task" title={task}>{title}</span>
    <span className="tool-meta">
      <ApprovalTag approval={approval} />
      <span className={plain ? "sr-only" : "subagent-status"}>{tr(`web.subagent.status.${status}`)}</span>
      {meta.filter(Boolean).map((part) => <span key={part} className="tool-meta-part">{part}</span>)}
    </span>
    <span className="tool-st"><SubagentGlyph tone={tone} /></span>
  </>;
}

/** Built like any tool card: the outer element carries the ids, which is what a locate highlights. */
export function SubagentShell({ tone, className = "", enter = false, nested = false, children, ...data }: {
  tone: SubagentTone; className?: string; enter?: boolean; nested?: boolean; children: ReactNode;
  "data-call-id"?: string; "data-agent-task-id"?: string;
}) {
  const outer = nested ? "subagent-item" : `tl-indent${enter ? " enter" : ""}`;
  return <div className={outer} {...data}>
    <section className={`tool tool-card subagent-card${className}`} data-status={CARD_STATUS[tone] ?? tone}>
      {children}
    </section>
  </div>;
}

/** One call to a subagent as a card like any other step's. Opens to a short preview. */
export function SubagentCard({ agent: subagent, callId = subagent.tool_call_id, enter = false, nested = false }: {
  agent: SubagentInfo; callId?: string; enter?: boolean; nested?: boolean;
}) {
  const { calls } = useContext(SubagentContext);
  const agent = atCall(subagent, callId, calls);
  const tr = useT();
  const [open, setOpen] = useState(false);
  useRevealed(agent, callId, setOpen);
  const openDetail = useContext(OpenSubagentContext);
  const approval = useSpawnApproval(callId);
  const running = agent.status === "running";
  const now = useNow(running);
  // While it runs, its steps count up in the line below with what it is doing.
  const meta = [callId === agent.tool_call_id ? "" : tr("web.subagent.goes_on"), running ? "" : subagentSteps(agent, tr), subagentElapsed(agent, now)];
  const note = stopReason(agent, tr) || subagentRunning(agent, tr);
  return <SubagentShell tone={subagentTone(agent)} className={open ? " open" : ""} enter={enter} nested={nested}
    data-agent-task-id={agent.task_id} data-call-id={callId || undefined}>
    <button type="button" className="tool-card-head tool-head" aria-expanded={open} onClick={() => setOpen(!open)}>
      <SubagentHead title={subagentTitle(agent)} agent={agent.agent} task={agent.task} status={subagentStatus(agent)}
        tone={subagentTone(agent)} meta={meta} approval={approval} />
      <CaretRight size={14} className="tool-chev" aria-hidden="true" />
    </button>
    <div className="subagent-actions">
      <StopSubagents agents={[agent]} />
      {openDetail && <button type="button" className="icon-button" title={tr("web.subagent.open_detail")}
        aria-label={tr("web.subagent.open_detail")} onClick={() => openDetail(agent.task_id)}>
        <Icon name="panel" size={14} />
      </button>}
    </div>
    {note && <p className="subagent-note" title={note}>{note}</p>}
    {open && <SubagentPreview agent={agent} callId={callId} />}
  </SubagentShell>;
}
