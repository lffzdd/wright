import { Check, ListChecks } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { toolCategory, toolLabel } from "./toolKinds";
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

/** Standalone plan card (reference `.plan-card`), distinct from expandable tool rows. */
export function PlanTimelineCard({ name, plan, rejection, body, focusId, attempted, enter, callId }: {
  /** The tool's name, shown as the card title like any other tool card. */
  name: string;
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
  const done = plan.steps.filter((step) => step.status === "completed").length;
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className={`plan-card${rejection ? " rejected" : ""}`}>
      <div className="pc-head"><ListChecks size={14} aria-hidden="true" />{toolLabel(name)}
        {rejection && <span className="denied-pill">{tr("web.plan.not_applied")}</span>}
        <span className="count">{tr("web.plan.count", { done, total: plan.steps.length })}</span>
      </div>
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
      {rejection && body && <p className="plan-rejection">{body}</p>}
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
  return { name, plan, rejection, focusId, attempted: rejection ? attemptedStatus(args, focusId) : undefined, body: rejection ? body : "" };
}

/** The status a plan update asked for on one step, from either the single-step or the list form of its arguments. */
function attemptedStatus(args: Record<string, unknown> | undefined, stepId: string | undefined): string | undefined {
  if (!args || !stepId) return undefined;
  const steps = Array.isArray(args.steps) ? args.steps as Array<Record<string, unknown>> : [];
  const listed = steps.find((step) => step && textOf(step.id) === stepId);
  if (listed) return textOf(listed.status) || undefined;
  return textOf(args.step_id) === stepId ? textOf(args.status) || undefined : undefined;
}
