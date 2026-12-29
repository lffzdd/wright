import { useEffect, useEffectEvent, useState } from "react";
import { api } from "../api";
import type { RunsBeside, WorksRecent } from "../types";

/** The conversation of a scheduled run has the id of the run, also after someone continued it. */
export const isRun = (sessionId: string | null) => Boolean(sessionId?.startsWith("run_"));

export type RunOnScreen = RunsBeside & {
  runId: string;
  /** Only looked at; one that was continued is a conversation in the list. */
  onlySeen: boolean;
};

/** The scheduled run on screen with the others of its schedule. Being on screen, it is seen. */
export function useRunOnScreen(
  projectId: string, sessionId: string | null, listed: boolean, schedules: WorksRecent["schedules"],
  see: (runId: string) => void,
): RunOnScreen | null {
  const runId = projectId && isRun(sessionId) ? sessionId : null;
  const [found, setFound] = useState<{ runId: string; beside: RunsBeside } | null>(null);
  const beside = found && found.beside.runs.some(({ id }) => id === runId) ? found.beside : null;
  const last = schedules.find(({ id }) => id === beside?.schedule)?.run;
  const seen = useEffectEvent(see);
  useEffect(() => { if (runId) seen(runId); }, [runId]);
  useEffect(() => {
    if (!runId) return undefined;
    let live = true;
    api.scheduledRun(projectId, runId)
      .then((answer) => { if (live) setFound({ runId, beside: answer }); }, () => undefined);
    return () => { live = false; };
  }, [projectId, runId, last?.id, last?.status]);
  return runId && beside ? { ...beside, runId, onlySeen: !listed } : null;
}
