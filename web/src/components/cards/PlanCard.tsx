import { CaretRight, Check, ListChecks } from "@phosphor-icons/react";
import { useContext, useEffect, useState } from "react";
import { useT } from "../../i18n";
import { LatestPlanContext } from "../timeline/latestPlan";
import { RevealCallContext } from "../timeline/revealCall";
import { ToolError } from "./ToolCardBody";
import { StatusGlyph, cardStatus } from "./toolHead";
import { localizedToolLabel, toolCategory } from "./toolKinds";
import { textOf } from "./values";

type PlanStep = { id: string; title: string; status: string; note?: string };
export type PlanView = { objective: string; steps: PlanStep[] };
export type PlanRejection = { code: string; params: Record<string, string> };

/** The plan rule that turned an update down, from ToolResult.display; the plan itself did not change. */
export function planRejection(display: unknown): PlanRejection | null {
  const rejected = display && typeof display === "object" ? (display as Record<string, unknown>).rejected : null;
  if (!rejected || typeof rejected !== "object") return null;
  const { code, params } = rejected as Record<string, unknown>;
  return {
    code: textOf(code),
    params: params && typeof params === "object" ? Object.fromEntries(Object.entries(params).map(([key, value]) => [key, textOf(value)])) : {},
  };
}

/** The plan a plan tool returned, or null when its result holds none. */
export function planOf(source: Record<string, unknown> | null | undefined): PlanView | null {
  if (!source || !Array.isArray(source.steps)) return null;
  const steps = (source.steps as Array<Record<string, unknown>>).filter((step) => step && typeof step === "object")
    .map((step) => ({ id: textOf(step.id), title: textOf(step.title), status: textOf(step.status) || "pending", note: textOf(step.note) }));
  return { objective: textOf(source.objective), steps };
}

function planRowClass(status: string): string {
  if (status === "completed" || status === "skipped") return "done";
  if (status === "in_progress" || status === "blocked") return "active";
  return "todo";
}

/** How an update touched each step: the step it changed stands out; a step that blocked a rejected update is marked. */
function stepEmphasis(step: PlanStep, focusId: string | undefined, rejection?: PlanRejection | null): string {
  if (!focusId) return "";
  if (step.id === focusId) return "focus";
  return rejection && step.id === rejection.params.active_id ? "blocker" : "dim";
}

/** The plan as a checklist: the objective, then each step with its status and note. */
function PlanChecklist({ plan, rejection, focusId, attempted }: {
  plan: PlanView; rejection?: PlanRejection | null; focusId?: string; attempted?: string;
}) {
  const tr = useT();
  return <div className="plan-body">
    {plan.objective && <p className="pc-objective">{plan.objective}</p>}
    <ul className="todo plan-checklist">
      {plan.steps.map((step) => <li key={step.id || step.title}
        className={[planRowClass(step.status), step.status, stepEmphasis(step, focusId, rejection)].filter(Boolean).join(" ")}>
        <span className="cb" aria-hidden="true">{step.status === "completed" ? <Check size={10} weight="bold" /> : null}</span>
        <span className="pc-step">
          <span className="tx">{step.title}</span>
          {step.note && <small className="pc-note">{step.note}</small>}
          {rejection && attempted && step.id === focusId
            && <small className="pc-note plan-attempt">{tr("web.plan.tried", { status: tr(`web.plan.status.${attempted}`) })}</small>}
        </span>
      </li>)}
    </ul>
  </div>;
}

/**
 * What one update did, for the folded header: a new or renamed objective, else the step it
 * started, else the last step it finished, else the first step it touched.
 */
type UpdateSummary = { status: string; title: string };

function updateSummary(plan: PlanView, args: Record<string, unknown> | undefined): UpdateSummary | null {
  const objective = textOf(args?.objective);
  if (objective) return { status: "", title: objective };
  const sent = (Array.isArray(args?.steps) ? args.steps as Array<Record<string, unknown>> : [])
    .filter((step) => step && typeof step === "object");
  const pick = sent.find((step) => step.status === "in_progress")
    ?? [...sent].reverse().find((step) => step.status === "completed") ?? sent[0];
  if (!pick) return null;
  const pickId = textOf(pick.id);
  const known = plan.steps.find((step) => (pickId && step.id === pickId) || step.title === textOf(pick.title));
  const title = known?.title || textOf(pick.title);
  return title ? { status: textOf(pick.status), title } : null;
}

/**
 * A plan update as a tool card: folded, its header says what the update did and how far the
 * plan is; open, the checklist, and why the update was turned down when it was. The latest
 * applied update starts open while steps are left; earlier ones, and a finished plan, start folded.
 */
export function PlanToolCard({ name, phase, args, plan, rejection, body, focusId, attempted, enter, callId }: {
  name: string;
  phase?: string;
  args?: Record<string, unknown>;
  plan: PlanView;
  rejection?: PlanRejection | null;
  body?: string;
  /** The step this update changed, or the step a rejected update tried to change. */
  focusId?: string;
  /** The status a rejected update tried to set on the focused step. */
  attempted?: string;
  enter?: boolean;
  callId?: string;
}) {
  const tr = useT();
  const latest = useContext(LatestPlanContext);
  const [toggled, setToggled] = useState<boolean | null>(null);
  const reveal = useContext(RevealCallContext);
  const revealId = reveal?.callId;
  const revealRequest = reveal?.request;
  useEffect(() => {
    if (revealId && callId && revealId === callId) setToggled(true);
  }, [revealId, revealRequest, callId]);
  const finished = plan.steps.every((step) => step.status === "completed" || step.status === "skipped");
  const open = toggled ?? (!rejection && !finished && Boolean(callId) && callId === latest);
  const done = plan.steps.filter((step) => step.status === "completed").length;
  const summary = updateSummary(plan, args);
  const status = cardStatus(phase, false);
  const summaryText = summary && [summary.status && tr(`web.plan.status.${summary.status}`), summary.title]
    .filter(Boolean).join(" · ");
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className={`tool tool-card plan-tool${open ? " open" : ""}`} data-status={status} data-kind="plan">
      <button type="button" className="tool-card-head tool-head" aria-expanded={open} onClick={() => setToggled(!open)}>
        <span className="tool-ic" aria-hidden="true"><ListChecks size={14} /></span>
        <span className="tool-name">{localizedToolLabel(name, tr)}</span>
        {summaryText && <span className="tool-arg" title={summaryText}>{summaryText}</span>}
        <span className="tool-meta">
          {rejection && <span className="denied-pill">{tr("web.plan.not_applied")}</span>}
          <span className="tool-meta-part">{tr("web.plan.count", { done, total: plan.steps.length })}</span>
        </span>
        <span className="tool-st" aria-hidden="true"><StatusGlyph status={status} /></span>
        <CaretRight size={14} className="tool-chev" aria-hidden="true" />
      </button>
      {open && <div className="tool-card-body tool-body">
        <PlanChecklist plan={plan} rejection={rejection} focusId={focusId} attempted={attempted} />
        {rejection && body && <ToolError text={body} tone="warning" />}
      </div>}
    </section>
  </div>;
}

/** What a plan tool call shows as a plan card, or null when it is an ordinary tool row. */
export function planCardPayload({ name, phase, display, data, args, err }: {
  name: string;
  phase: string | undefined;
  display: unknown;
  data: unknown;
  args?: Record<string, unknown>;
  err?: string;
}) {
  const metricSource = data && typeof data === "object" ? data as Record<string, unknown> : null;
  const rejection = phase === "failed" && toolCategory(name) === "plans" ? planRejection(display) : null;
  const planSource = display && typeof display === "object" ? display as Record<string, unknown> : metricSource;
  const plan = toolCategory(name) === "plans" && (phase !== "failed" || rejection) ? planOf(planSource) : null;
  if (!plan || !plan.steps.length) return null;
  const focusId = rejection ? rejection.params.step_id : textOf(args?.step_id) || undefined;
  const body = err || textOf(metricSource?.err);
  return { name, phase, args, plan, rejection, focusId, attempted: rejection ? attemptedStatus(args, focusId) : undefined, body: rejection ? body : "" };
}

/** The status a plan update asked for on one step, from either the single-step or the list form of its arguments. */
function attemptedStatus(args: Record<string, unknown> | undefined, stepId: string | undefined): string | undefined {
  if (!args || !stepId) return undefined;
  const steps = Array.isArray(args.steps) ? args.steps as Array<Record<string, unknown>> : [];
  const listed = steps.find((step) => step && textOf(step.id) === stepId);
  if (listed) return textOf(listed.status) || undefined;
  return textOf(args.step_id) === stepId ? textOf(args.status) || undefined : undefined;
}
