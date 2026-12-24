import { ListChecks } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";

const DONE = ["completed", "skipped"];

/** The steps left in a plan that Plan mode wrote and nothing has carried out yet. */
export function openPlanSteps(state: ViewState): number {
  const { interaction_mode: interaction, permission_mode: permission } = state.session;
  if (interaction !== "plan" && (interaction === "ask" || permission !== "plan")) return 0;
  return (state.plan.steps ?? []).filter((step) => !DONE.includes(step.status)).length;
}

/**
 * One line above the composer when a plan waits for the go-ahead. Starting it leaves Plan mode;
 * typing a message instead stays there and revises the plan.
 */
export function PlanReady({ state, busy, onStart, onError }: {
  state: ViewState; busy: boolean;
  onStart: (permissionMode?: string) => Promise<void>; onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [starting, setStarting] = useState(false);
  const steps = openPlanSteps(state);
  if (busy || !steps || state.queued_commands.length > 0) return null;
  const start = (permissionMode?: string) => {
    setStarting(true);
    onStart(permissionMode).catch(onError).finally(() => setStarting(false));
  };
  // Without this choice every file of the plan would be asked about.
  const asks = ["default", "plan"].includes(state.session.permission_mode ?? "default");
  return <div className="plan-ready runbar">
    <ListChecks size={14} aria-hidden="true" />
    <span className="plan-ready-text">
      {tr(steps === 1 ? "web.plan.ready_one" : "web.plan.ready", { count: steps })}
    </span>
    {asks && <button type="button" className="button" disabled={starting} title={tr("web.plan.start_edits_hint")}
      onClick={() => start("acceptEdits")}>{tr("web.plan.start_edits")}</button>}
    <button type="button" className="button primary" disabled={starting} onClick={() => start()}>
      {tr("web.plan.start")}
    </button>
  </div>;
}
