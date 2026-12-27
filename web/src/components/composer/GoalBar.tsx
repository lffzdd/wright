import { CheckCircle, Pause, Play, Target, WarningCircle, X } from "@phosphor-icons/react";
import { useState } from "react";
import { useT } from "../../i18n";
import type { GoalAction, SessionGoal } from "../../types";
import { goalProgress, goalState } from "./goalText";

function StateIcon({ goal }: { goal: SessionGoal }) {
  if (goal.status === "done") return <CheckCircle size={14} weight="fill" className="goal-done" aria-hidden="true" />;
  if (goal.status === "blocked") return <WarningCircle size={14} className="goal-needs" aria-hidden="true" />;
  return <Target size={14} aria-hidden="true" />;
}

/** The goal of the session above the composer: how it stands, and the ways to pause, go on with or end it. */
export function GoalBar({ goal, readOnly, onChange, onError }: {
  goal: SessionGoal;
  /** The session can only be read. */
  readOnly: boolean;
  onChange: (action: GoalAction) => Promise<void>;
  onError: (error: unknown) => void;
}) {
  const tr = useT();
  const [chosen, setChosen] = useState<boolean | null>(null);
  // What it needs from the person is there without a click.
  const open = chosen ?? goal.status === "blocked";
  const [pending, setPending] = useState(false);
  const change = (action: GoalAction) => {
    setPending(true);
    onChange(action).catch(onError).finally(() => setPending(false));
  };
  const progress = goalProgress(goal, tr);
  const going = goal.status === "active" || goal.status === "waiting";
  return <div className={`goal-bar runbar ${goal.status}`} role="status">
    <StateIcon goal={goal} />
    <button type="button" className="rb-act" aria-expanded={open} title={tr("web.goal.details")} onClick={() => setChosen(!open)}>
      <b>{goalState(goal, tr)}</b> {goal.objective}
    </button>
    {goal.turns > 0 && <span className="rb-tok">{tr(goal.turns === 1 ? "web.goal.turns_one" : "web.goal.turns", { count: goal.turns })}</span>}
    {!readOnly && going && <button type="button" className="icon-button" disabled={pending}
      aria-label={tr("web.goal.pause")} title={tr("web.goal.pause_hint")} onClick={() => change("pause")}>
      <Pause size={14} aria-hidden="true" /></button>}
    {!readOnly && goal.status !== "active" && goal.status !== "done" && <button type="button" className="icon-button" disabled={pending}
      aria-label={tr("web.goal.resume")} title={tr("web.goal.resume")} onClick={() => change("resume")}>
      <Play size={14} aria-hidden="true" /></button>}
    {!readOnly && <button type="button" className="icon-button" disabled={pending}
      aria-label={tr("web.goal.clear")} title={tr("web.goal.clear")} onClick={() => change("clear")}>
      <X size={14} aria-hidden="true" /></button>}
    {open && <div className="goal-details">
      <p>{goal.objective}</p>
      {goal.reason && <p className="goal-reason">{goal.reason}</p>}
      {progress && <small>{progress}</small>}
    </div>}
  </div>;
}
