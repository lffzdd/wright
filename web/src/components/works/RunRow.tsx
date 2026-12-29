import type { RunOnScreen } from "../../app/useRunOnScreen";
import { shortTime } from "../inspector/Inspector";

/** Under its work in the sidebar while one reads it: a scheduled run that is no conversation of its own. */
export function RunRow({ work, onScreen }: { work: string; onScreen: RunOnScreen | null }) {
  if (!onScreen?.onlySeen || onScreen.work !== work) return null;
  const run = onScreen.runs.find(({ id }) => id === onScreen.runId);
  return <div className="work-run" aria-current="page">
    <span>{onScreen.name}</span>{run && <time>{shortTime(run.at)}</time>}
  </div>;
}
