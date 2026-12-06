import { CaretRight } from "@phosphor-icons/react";
import { Fragment, useContext, useEffect, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import { RevealCallContext } from "./revealCall";
import { summarizeSteps, summaryCategories, type Step } from "./steps";

/** Fewer steps than this stay flat: a one-line summary would be about as tall as the steps. */
export const PROCESS_FOLD_MIN_STEPS = 4;

/** One row of a finished turn's work before its answer; `folds` rows hide while the work is folded. */
export type ProcessEntry = { key: string; node: ReactNode; folds: boolean };

/** Call and context ids inside the folded steps, so a reveal from another panel can open the fold. */
function revealIds(steps: Step[]): Set<string> {
  const ids = new Set<string>();
  for (const step of steps) {
    const item = step.item;
    if (item) {
      ids.add(item.call_id || item.id);
      if (item.id.endsWith(":reason")) ids.add(`${item.id}ing`);
    } else if (step.tool) ids.add(step.tool.call_id);
  }
  return ids;
}

/**
 * A finished turn's work, folded into one line under the prompt so the answer is in view:
 * what it did, by kind, and how many calls failed. Opening it shows the steps where they were.
 * Edits and questions are not folded: they are the results and decisions, not the process.
 */
export function TurnProcess({ steps, entries }: { steps: Step[]; entries: ProcessEntry[] }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const reveal = useContext(RevealCallContext);
  const revealCall = reveal?.callId;
  const revealContext = reveal?.contextId;
  const revealRequest = reveal?.request;
  useEffect(() => {
    if (!revealCall && !revealContext) return;
    const ids = revealIds(steps);
    if ((revealCall && ids.has(revealCall)) || (revealContext && ids.has(revealContext))) setOpen(true);
  }, [revealCall, revealContext, revealRequest, steps]);
  const summary = summarizeSteps(steps);
  const parts = summaryCategories(summary).map(([category, count]) => (
    tr(count === 1 ? `web.steps.${category}.one` : `web.steps.${category}`, { count })
  ));
  if (!parts.length) parts.push(tr("web.steps.reasoning"));
  return <>
    <div className="tl-indent process-fold">
      <button type="button" className={`process-fold-head${open ? " open" : ""}`} aria-expanded={open}
        aria-label={tr(open ? "web.steps.collapse" : "web.steps.expand")} onClick={() => setOpen(!open)}>
        <CaretRight size={12} weight="bold" className="process-fold-chev" aria-hidden="true" />
        <span className="process-fold-text">{parts.join(" · ")}</span>
        {summary.failed > 0 && <span className="process-fold-failed">{tr("web.steps.failed", { count: summary.failed })}</span>}
      </button>
    </div>
    {/* Folded rows stay mounted, only hidden, so a card opened while the turn ran is still open when unfolded. */}
    {entries.map((entry) => entry.folds
      ? <div key={entry.key} className="process-fold-item" hidden={!open}>{entry.node}</div>
      : <Fragment key={entry.key}>{entry.node}</Fragment>)}
  </>;
}
