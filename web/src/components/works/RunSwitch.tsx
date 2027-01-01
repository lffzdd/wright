import { CaretDown, CaretLeft, CaretRight } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import type { RunOnScreen } from "../../app/useRunOnScreen";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import { shortTime } from "../inspector/Inspector";
import { MenuButton } from "../ui/Menu";

type Run = RunOnScreen["runs"][number];
type Tone = "ok" | "bad" | "wait";

function toneOf(run: Run): Tone {
  if (run.status === "failed" || run.status === "unknown") return "bad";
  return run.refused || run.question ? "wait" : "ok";
}

/** Beside the title of a scheduled run: when it was, the ones before and after it, and all of them. */
export function RunSwitch({ runs: { onScreen, open: openRun } }: { runs: ScheduledRuns }) {
  const tr = useT();
  if (!onScreen) return null;
  const { runs, runId, work } = onScreen;
  const open = (id: string) => { void openRun(work, { run_id: id, openable: true }); };
  const at = runs.findIndex(({ id }) => id === runId);
  const earlier = runs.slice(at + 1).find(({ openable }) => openable);
  const later = runs.slice(0, at).reverse().find(({ openable }) => openable);
  const step = (run: Run | undefined, label: string, icon: ReactNode) => <button type="button"
    className="icon-button" disabled={!run} aria-label={label} data-tip={label} data-tip-pos="bottom"
    onClick={() => { if (run) open(run.id); }}>{icon}</button>;
  const became = (run: Run) => {
    if (toneOf(run) !== "wait") return tr(`web.panel.run_status.${run.status}`);
    return tr(run.refused ? "web.work.news_refused" : "web.work.news_asks");
  };
  return <span className="run-switch">
    {step(earlier, tr("web.runs.earlier"), <CaretLeft size={12} />)}
    <MenuButton label={tr("web.runs.all", { name: onScreen.name })} className="run-switch-at" align="start"
      items={runs.map((run) => ({
        label: shortTime(run.at), checked: run.id === runId, disabled: !run.openable && run.id !== runId,
        end: <em className="run-switch-end" data-tone={toneOf(run)}>{became(run)}</em>,
        onSelect: () => { if (run.id !== runId) open(run.id); },
      }))}>{shortTime(runs[at].at)}<CaretDown size={10} /></MenuButton>
    {step(later, tr("web.runs.later"), <CaretRight size={12} />)}
  </span>;
}
