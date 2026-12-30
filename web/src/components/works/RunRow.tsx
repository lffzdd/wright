import type { RunOnScreen } from "../../app/useRunOnScreen";
import { shortTime } from "../inspector/Inspector";

/** In the sidebar while one reads it: a scheduled run that is no conversation of its own. */
export function RunRow({ onScreen }: { onScreen: RunOnScreen | null }) {
  if (!onScreen?.onlySeen) return null;
  const run = onScreen.runs.find(({ id }) => id === onScreen.runId);
  return <div className="work-run" aria-current="page">
    <span>{onScreen.name}</span>{run && <time>{shortTime(run.at)}</time>}
  </div>;
}
