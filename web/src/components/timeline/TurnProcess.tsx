import { CaretRight } from "@phosphor-icons/react";
import { useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import { RevealCallContext } from "./revealCall";
import { summarizeSteps, summaryCategories, type Step } from "./steps";
import { SubagentContext } from "./subagentIndex";
import { subagentTone } from "./subagentText";

/** Fewer steps than this stay flat: a one-line summary would be about as tall as the steps. */
export const PROCESS_FOLD_MIN_STEPS = 4;

const UNFINISHED: ReadonlySet<string> = new Set(["planned", "awaiting_approval", "running"]);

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
 * A running turn shows the same line, saying it is working, with its steps open beneath it.
 */
export function TurnProcess({ steps, entries, running = false, flat = false }: {
  steps: Step[]; entries: ProcessEntry[]; running?: boolean;
  /** A short finished turn: no line and no rail, but the same rows, so cards keep their state. */
  flat?: boolean;
}) {
  const tr = useT();
  // Until the user picks, the work stays open while the turn runs and folds once it ends.
  const [choice, setChoice] = useState<boolean>();
  const open = choice ?? running;
  const reveal = useContext(RevealCallContext);
  const revealCall = reveal?.callId;
  const revealContext = reveal?.contextId;
  const revealRequest = reveal?.request;
  const words = entries.some((entry) => entry.folds && `${entry.key}:text` === revealContext);
  useEffect(() => {
    if (!revealCall && !revealContext) return;
    const ids = revealIds(steps);
    if (words || (revealCall && ids.has(revealCall)) || (revealContext && ids.has(revealContext))) setChoice(true);
  }, [revealCall, revealContext, revealRequest, steps, words]);
  const agents = useContext(SubagentContext)?.index;
  // One that was stopped or ran out of steps is not red on its row, so it is not counted in red here.
  const notFailed = useMemo(() => new Set([...agents?.values() ?? []]
    .filter((agent) => subagentTone(agent) !== "failed").map((agent) => agent.tool_call_id)), [agents]);
  const summary = summarizeSteps(steps, notFailed);
  // What waits for an answer or still runs is not done yet; its own row shows it.
  const done = running ? summarizeSteps(steps.filter((step) => !UNFINISHED.has(step.phase ?? "")), notFailed) : summary;
  const parts = summaryCategories(done).map(([category, count]) => (
    tr(count === 1 ? `web.steps.${category}.one` : `web.steps.${category}`, { count })
  ));
  if (!parts.length && !summaryCategories(summary).length) parts.push(tr("web.steps.reasoning"));
  if (running) parts.unshift(tr("web.steps.working"));
  const rowClass = (entry: ProcessEntry) => {
    if (flat) return "process-flat-item";
    return entry.folds ? "process-fold-item" : `process-keep-item${open ? " open" : ""}`;
  };
  return <>
    {!flat && <div className="tl-indent process-fold">
      <button type="button" className={`process-fold-head${open ? " open" : ""}${running ? " running" : ""}`} aria-expanded={open}
        aria-label={tr(open ? "web.steps.collapse" : "web.steps.expand")} onClick={() => setChoice(!open)}>
        <CaretRight size={12} weight="bold" className="process-fold-chev" aria-hidden="true" />
        <span className="process-fold-text">{parts.join(" · ")}</span>
        {summary.denied > 0 && <span className="process-fold-failed">{tr("web.steps.denied", { count: summary.denied })}</span>}
        {summary.failed > 0 && <span className="process-fold-failed">{tr("web.steps.failed", { count: summary.failed })}</span>}
      </button>
    </div>}
    {/*
      Folded rows stay mounted, only hidden, so a card opened while the turn ran is still open when unfolded.
      Edits and questions always show; once the work is open they join the rail with the steps around them.
    */}
    {entries.map((entry) => <div key={entry.key} className={rowClass(entry)}
      hidden={!flat && entry.folds && !open}>{entry.node}</div>)}
  </>;
}
