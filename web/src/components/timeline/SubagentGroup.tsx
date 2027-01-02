import { CaretRight } from "@phosphor-icons/react";
import { useContext, useEffect, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { arg } from "../cards/values";
import { RevealCallContext } from "./revealCall";
import type { Segment, Step } from "./steps";
import { StopSubagents } from "./StopSubagent";
import { SubagentCard, SubagentHead, SubagentShell } from "./SubagentCard";
import { goesOn, subagentTitle, useSubagents, type SubagentInfo } from "./subagentIndex";
import { subagentCounts } from "./subagentText";

const NOT_STARTED = new Set(["planned", "awaiting_approval", "running"]);

const stepCallId = (step: Step) => (step.item ? step.item.call_id || step.item.id : step.tool?.call_id) ?? "";

type Row = { step: Step; callId: string; agent?: SubagentInfo };

/** A delegation that has no subagent yet: the call is planned or waits for the person. */
function PendingCard({ step, callId, enter, nested }: {
  step: Step; callId: string; enter?: boolean; nested?: boolean;
}) {
  const tr = useT();
  const args = step.item?.arguments ?? step.tool?.arguments;
  const task = arg(args, ["task"]);
  const waiting = step.phase === "awaiting_approval";
  const tone = waiting ? "warn" : "stopped";
  return <SubagentShell tone={tone} enter={enter} nested={nested} data-call-id={callId}>
    <div className="tool-card-head tool-head">
      <SubagentHead title={subagentTitle({ title: arg(args, ["title"]), task, task_id: tr("web.subagent.label") })}
        agent={arg(args, ["agent"])} task={task} status={waiting ? "waiting" : "pending"} tone={tone} />
    </div>
  </SubagentShell>;
}

/** Folds the cards under one line that counts them; opens when another view points at one of them. */
function CardGroup({ rows, children }: { rows: Row[]; children: ReactNode }) {
  const tr = useT();
  const [open, setOpen] = useState(true);
  const reveal = useContext(RevealCallContext);
  const agents = rows.flatMap((row) => row.agent ?? []);
  const wanted = Boolean(reveal) && (rows.some((row) => row.callId === reveal?.callId)
    || agents.some((agent) => agent.task_id === reveal?.agentTaskId));
  useEffect(() => { if (wanted) setOpen(true); }, [wanted, reveal?.request]);
  return <div className="subagent-group">
    <div className="subagent-group-head">
      <button type="button" className={`process-fold-head${open ? " open" : ""}`} aria-expanded={open}
        onClick={() => setOpen(!open)}>
        <CaretRight size={12} className="process-fold-chev" aria-hidden="true" />
        <span className="process-fold-text">{subagentCounts(agents, rows.length, tr)}</span>
      </button>
      {agents.filter((agent) => agent.status === "running").length > 1 && <StopSubagents agents={agents} all />}
    </div>
    <div className="subagent-group-cards" hidden={!open}>{children}</div>
  </div>;
}

/** Subagents started one after another: a card each, under one line that counts them when there are several. */
export function SubagentGroup({ steps, sessionId, enter, live }: {
  steps: Step[]; sessionId?: string; enter?: boolean; live?: boolean;
}) {
  const index = useSubagents();
  const agents = [...index.values()];
  const rows: Row[] = steps.map((step) => {
    const callId = stepCallId(step);
    const again = index.get(goesOn(step.item?.arguments ?? step.tool?.arguments));
    const planned = NOT_STARTED.has(step.phase ?? "") && step.phase !== "running";
    const first = agents.find((agent) => agent.tool_call_id === callId);
    return { step, callId, agent: (planned ? undefined : again) ?? first };
  });
  // Refused or failed before a subagent existed: the call itself says why.
  const failed = rows.filter((row) => !row.agent && !NOT_STARTED.has(row.step.phase ?? ""));
  const listed = rows.filter((row) => !failed.includes(row));
  const grouped = listed.length > 1;
  const cards = listed.map(({ step, callId, agent }) => agent
    ? <SubagentCard key={callId} agent={agent} callId={callId} enter={!grouped && enter} nested={grouped} />
    : <PendingCard key={callId} step={step} callId={callId} enter={!grouped && enter} nested={grouped} />);
  return <>
    {listed.length > 0 && (grouped
      ? <div className={`tl-indent${enter ? " enter" : ""}`}><CardGroup rows={listed}>{cards}</CardGroup></div>
      : cards)}
    {failed.map(({ step }) => step.item ? toolCardFromTimeline(step.item, sessionId, enter, live)
      : toolCardFromState(step.tool!, sessionId, enter, live))}
  </>;
}

/**
 * Subagents that no spawn_agent call in view claims, such as ones from an older server.
 * One started by another subagent shows in that subagent's details instead.
 */
export function UnplacedSubagents({ placed }: { placed: ReadonlySet<string> }) {
  const index = useSubagents();
  const agents = [...index.values()].filter((agent) => !(agent.parent_id && index.has(agent.parent_id))
    && (!agent.tool_call_id || !placed.has(agent.tool_call_id)));
  if (!agents.length) return null;
  return <>
    {agents.map((agent) => <SubagentCard key={agent.task_id} agent={agent} />)}
  </>;
}

/** Calls in the transcript that started a subagent, so its row can take their place. */
export function spawnCallIds(segments: Segment[]): Set<string> {
  const steps = segments.flatMap((segment) => segment.type === "steps" ? segment.steps : []);
  return new Set(steps.filter((step) => step.name === "spawn_agent").map(stepCallId).filter(Boolean));
}
