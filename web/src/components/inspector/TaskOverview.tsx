import { CaretRight, Check } from "@phosphor-icons/react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import type { PlanStep, ViewState, WaitReason } from "../../types";
import { knownStatus, subagentProgress, tone } from "../timeline/SubagentProgress";
import { ancestorsOf, subagentIndex, subagentTitle, type SubagentInfo } from "../timeline/subagentIndex";
import type { InspectorTab } from "./InspectorTabs";

const ACTIVE_STEP = ["in_progress", "running", "active"];
/** Notes longer than this clamp to two lines and expand on click. */
const LONG_STEP_NOTE = 80;

/** One row of the session summary; it opens the tab it describes. */
export type OverviewRow = { tab: InspectorTab; label: string; value: string; alert?: boolean };

/** Time of day for today, otherwise a short date and time; the full stamp stays in the tooltip. */
export function shortTime(seconds: number, now = new Date()): string {
  const date = new Date(seconds * 1000);
  const sameDay = date.toDateString() === now.toDateString();
  return sameDay
    ? date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const titleCase = (value: string) => value.replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());

// The icon already says done, doing or to do; only other states (blocked, skipped…) are spelled out.
function stepMeta(status: string, note?: string) {
  const label = titleCase(status);
  const detail = note?.trim();
  if (["completed", "pending", ...ACTIVE_STEP].includes(status)) return detail ?? "";
  if (!detail) return label;
  if (detail.toLowerCase().startsWith(label.toLowerCase())) return detail[0].toUpperCase() + detail.slice(1);
  return `${label} · ${detail}`;
}

function useWaitText() {
  const tr = useT();
  return (wait: WaitReason) => {
    const label = tr(`web.plan_wait.${wait.kind}`);
    return wait.detail ? `${label} · ${wait.detail}` : label;
  };
}

/** Ticks once a second while a step of a live plan is running, so its elapsed time counts up. */
function useClock(plan: ViewState["plan"], live: boolean) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    setNow(Date.now());
    const running = plan.steps?.some((step) => step.started_at !== null && step.ended_at === null);
    if (!live || !plan.observed_at || !running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [live, plan]);
  return now;
}

/** A timeline node: done shows a check, the current step a live dot, the rest their number. */
function StepNode({ step, index }: { step: PlanStep; index: number }) {
  if (step.status === "completed") return <Check size={10} weight="bold" />;
  return ACTIVE_STEP.includes(step.status) ? <i /> : index + 1;
}

function StepNote({ note, expanded, onToggle }: { note: string; expanded: boolean; onToggle: () => void }) {
  if (note.length <= LONG_STEP_NOTE) return <small className="step-note">{note}</small>;
  return <button type="button" className={`step-note-toggle${expanded ? " expanded" : ""}`} aria-expanded={expanded}
    title={expanded ? undefined : note} onClick={onToggle}><span className="step-note">{note}</span></button>;
}

function StepRow({ step, index, duration, expanded, onToggle }: {
  step: PlanStep; index: number; duration: string; expanded: boolean; onToggle: () => void;
}) {
  const tr = useT();
  const waitText = useWaitText();
  const active = ACTIVE_STEP.includes(step.status);
  const note = stepMeta(step.status, step.note);
  const ended = typeof step.ended_at === "number" ? step.ended_at : null;
  // The row shows how long; the full wording and end time sit in the tooltip.
  const timeTitle = [
    duration && tr("web.step_elapsed", { duration }),
    ended !== null && tr("web.step_ended", { time: new Date(ended * 1000).toLocaleString() }),
  ].filter(Boolean).join(" · ");
  const timeText = duration || (ended !== null ? shortTime(ended) : "");
  const statusKey = `web.plan.status.${step.status}`;
  const statusLabel = tr(statusKey) === statusKey ? step.status : tr(statusKey);
  return <li className={`step-card ${step.status}`}>
    <span className="step-node" aria-hidden="true"><StepNode step={step} index={index} /></span>
    <span className="sr-only">{statusLabel}: </span>
    <div className="step-body">
      <div className="step-head">
        <strong title={step.title}>{step.title}</strong>
        {active && <span className="current-step">{tr("web.current_step")}</span>}
        {timeText && <span className="step-time" title={timeTitle} aria-label={timeTitle}>{timeText}</span>}
      </div>
      {note && <StepNote note={note} expanded={expanded} onToggle={onToggle} />}
      {step.wait_reason && <small className="plan-wait" role="status">{waitText(step.wait_reason)}</small>}
    </div>
  </li>;
}

function PlanSteps({ state, live }: { state: ViewState; live: boolean }) {
  const tr = useT();
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const clock = useClock(state.plan, live);
  const steps = state.plan.steps ?? [];
  const done = steps.filter((step) => step.status === "completed").length;
  const current = steps.findIndex((step) => ACTIVE_STEP.includes(step.status));
  const observedAt = state.plan.observed_at;
  const timing = (step: PlanStep) => {
    if (typeof step.elapsed_ms !== "number") return "";
    const running = live && step.ended_at === null && typeof observedAt === "number";
    const extra = running ? Math.max(0, clock - observedAt * 1000) : 0;
    return `${((step.elapsed_ms + extra) / 1000).toFixed(1)}s`;
  };
  const toggle = (id: string) => setExpanded((open) => {
    const next = new Set(open);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  return <section className="goal-card inspector-plan">
    <div className="card-kicker"><span>{tr("web.execution_plan")}</span>
      <span>{current >= 0 ? tr("web.step_active", { step: current + 1 }) : `${done}/${steps.length}`}</span></div>
    <ol className="step-list">{steps.map((step, index) => <StepRow key={step.id} step={step} index={index}
      duration={timing(step)} expanded={expanded.has(step.id)} onToggle={() => toggle(step.id)} />)}</ol>
  </section>;
}

/** The Overview tab: the goal, the plan, where each detail tab stands, and spawned subagents. */
/**
 * Every subagent of the session, from the same index as the cards in the conversation:
 * status, task and progress, each opening its card there.
 */
function SubagentList({ index, onShow }: {
  index: Map<string, SubagentInfo>; onShow?: (callId: string, agentTaskId: string) => void;
}) {
  const tr = useT();
  const agents = [...index.values()];
  return <section className="goal-card">
    <div className="card-kicker"><span>{tr("web.subagents")}</span>
      <span>{tr("web.spawned_count", { count: agents.length })}</span></div>
    {agents.map((agent) => {
      const status = knownStatus(agent.status);
      const progress = subagentProgress(agent, tr, { cost: false });
      // A nested subagent's own call is inside its parent's card; the turn unfolds for the top one.
      const top = index.get(ancestorsOf(index, agent.task_id).at(-1) ?? "") ?? agent;
      const show = onShow && top.tool_call_id ? () => onShow(top.tool_call_id, agent.task_id) : undefined;
      return <button type="button" className="subagent-row" key={agent.task_id} data-tone={tone(status)}
        disabled={!show} onClick={show} title={agent.task}>
        <span className="status-dot" aria-hidden="true" />
        <span className="subagent-row-main">
          <span className="subagent-row-task">{subagentTitle(agent)}</span>
          {progress && <span className="subagent-row-meta">{progress}</span>}
        </span>
        <span className="subagent-row-status">{tr(`web.subagent.status.${status}`)}</span>
        {show && <CaretRight size={11} weight="bold" aria-hidden="true" />}
      </button>;
    })}
  </section>;
}

export function TaskOverview({ state, live, rows, onTab, onShowSubagent }: {
  state: ViewState;
  /** The session is running now, so a running step's time counts up. */
  live: boolean;
  rows: OverviewRow[];
  onTab: (tab: InspectorTab) => void;
  /** Scrolls the conversation to a subagent's card and opens it. */
  onShowSubagent?: (callId: string, agentTaskId: string) => void;
}) {
  const tr = useT();
  const waitText = useWaitText();
  const steps = state.plan.steps ?? [];
  const done = steps.filter((step) => step.status === "completed").length;
  const subagents = subagentIndex(state.agents, state.subagents);
  const goal = state.plan.objective || state.session.user_goal;
  return <div className="inspector-body in-body" role="tabpanel" id="inspector-panel-task"
    aria-labelledby="inspector-tab-task">
    <section className="goal-card">
      <div className="card-kicker"><span>{tr("web.goal")}</span>
        {steps.length > 0 && <span className="goal-progress-copy">
          {tr("web.steps_completed", { done, total: steps.length })}</span>}</div>
      {goal ? <p>{goal}</p> : <p className="empty-small">{tr("web.no_goal")}</p>}
      {steps.length > 0
        && <div className="progress"><i style={{ width: `${Math.round((done / steps.length) * 100)}%` }} /></div>}
    </section>
    {state.plan.wait_reason && <p className="hint plan-wait" role="status">{waitText(state.plan.wait_reason)}</p>}
    {steps.length > 0 && <PlanSteps state={state} live={live} />}
    {/* Where things stand, one row per detail tab; each row opens its tab. */}
    <section className="goal-card overview-glance" aria-label={tr("web.overview.session")}>
      <div className="card-kicker"><span>{tr("web.overview.session")}</span></div>
      <div className="overview-rows">
        {rows.map((row) => <button key={row.tab} type="button" className={`overview-row${row.alert ? " alert" : ""}`}
          onClick={() => onTab(row.tab)}>
          <span className="overview-label">{row.label}</span>
          <span className="overview-value">{row.value}</span>
          <CaretRight size={11} weight="bold" aria-hidden="true" />
        </button>)}
      </div>
    </section>
    {subagents.size > 0 && <SubagentList index={subagents} onShow={onShowSubagent} />}
    {!steps.length && !subagents.size
      && <p className="in-empty inspector-task-empty">{tr("web.inspector_task_empty")}</p>}
  </div>;
}
