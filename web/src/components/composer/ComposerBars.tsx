import type { ViewState } from "../../types";
import { QueuedCommands } from "../timeline/Timeline";
import { PlanReady } from "./PlanReady";
import { RunStatus } from "./RunStatus";
import { SubagentsBar } from "./SubagentsBar";

/** What stands between the conversation and the composer: running work, queued messages, a plan to start. */
export function ComposerBars({ state, live, busy, onOpenSubagents, onStop, onCancelQueued, onStartPlan, onError }: {
  state: ViewState;
  /** The session is open, not only shown from its saved history. */
  live: boolean;
  busy: boolean;
  onOpenSubagents: () => void;
  onStop: () => void;
  onCancelQueued: (commandId: string) => void;
  onStartPlan: (permissionMode?: string) => Promise<void>;
  onError: (error: unknown) => void;
}) {
  return <>
    {live && <SubagentsBar state={state} onOpen={onOpenSubagents} />}
    {live && <RunStatus state={state} onStop={onStop} />}
    {live && <QueuedCommands items={state.queued_commands} onCancel={onCancelQueued} />}
    <PlanReady state={state} busy={busy} onStart={onStartPlan} onError={onError} />
  </>;
}
