import { useEffect, useState } from "react";
import { api } from "../api";
import type { RunRefusals } from "../types";
import type { ScheduledRuns } from "./useScheduledRuns";

const GOING_ON = new Set(["pending", "dispatched", "running", "queued", "waiting_retry"]);

/** What the scheduled run on screen was not allowed to do, allowing it, and running its schedule again. */
export function useRunRefusals(
  runId: string, projectId: string, runs: ScheduledRuns, onError: (error: unknown) => void,
) {
  const [found, setFound] = useState<RunRefusals | null>(null);
  const [busy, setBusy] = useState("");
  /** The run that was started from here, until the schedule tells how it went. */
  const [started, setStarted] = useState("");
  useEffect(() => {
    let live = true;
    // An extra here: the conversation tells the same in words.
    api.runRefusals(projectId, runId).then((answer) => { if (live) setFound(answer); }, () => undefined);
    return () => { live = false; };
  }, [projectId, runId]);

  const once = async (what: string, act: () => Promise<void>) => {
    setBusy(what);
    try { await act(); } catch (error) { onError(error); } finally { setBusy(""); }
  };
  const allow = (item: string) => once(item, async () => setFound(await api.allowRefused(projectId, runId, item)));
  const again = () => once("again", async () => {
    if (found?.schedule) setStarted(String((await api.scheduleAction(projectId, found.schedule, "run")).id));
  });

  const row = runs.schedules.find(({ id }) => id === found?.schedule);
  const newest = row && row.run.id !== runId ? row.run : null;
  const awaited = Boolean(started) && newest?.id !== started;
  const running = busy === "again" || awaited || Boolean(newest && GOING_ON.has(newest.status));
  const items = found?.items ?? [];
  const settled = items.every((item) => item.allowed || item.why);
  return {
    items, busy, running, allow, again: found?.schedule ? again : undefined,
    /** Nothing left to do about it: the schedule has gone well since. */
    over: settled && !started && newest?.status === "completed" && !newest.refused,
    openNewest: row && newest && !running
      ? () => runs.open(row.work, { run_id: newest.id, openable: newest.openable }) : undefined,
  };
}
