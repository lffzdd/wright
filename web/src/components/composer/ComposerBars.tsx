import type { ScheduledRuns } from "../../app/useScheduledRuns";
import type { GoalAction, ViewState } from "../../types";
import { QueuedCommands } from "../timeline/Timeline";
import { GoalBar } from "./GoalBar";
import { ProjectHooksApproval, SessionHooksApproval } from "./HooksApproval";
import { ProjectMcpApproval, SessionMcpApproval } from "./McpApproval";
import { PlanReady } from "./PlanReady";
import { RunRefusalsBar } from "./RunRefusalsBar";
import { RunStatus } from "./RunStatus";
import { SubagentsBar } from "./SubagentsBar";

/** What stands between the conversation and the composer: running work, queued messages, a plan to start. */
export function ComposerBars({
  state, live, busy, hideWaitingStatus = false, onOpenSubagents, onStop, onCancelQueued, onStartPlan, onGoal,
  onError, runs,
}: {
  state: ViewState;
  /** The session is open, not only shown from its saved history. */
  live: boolean;
  busy: boolean;
  /** Suppresses the duplicate waiting line when the live approval or question card sits directly above. */
  hideWaitingStatus?: boolean;
  onOpenSubagents: () => void;
  onStop?: () => void;
  onCancelQueued: (commandId: string) => void;
  onStartPlan: (permissionMode?: string) => Promise<void>;
  onGoal: (action: GoalAction) => Promise<void>;
  onError: (error: unknown) => void;
  runs: ScheduledRuns;
}) {
  return <>
    <RunRefusalsBar runId={state.session.session_id} projectId={state.session.project_id ?? ""}
      runs={runs} onError={onError} />
    {state.session.goal && <GoalBar key={state.session.goal.id} goal={state.session.goal}
      readOnly={state.session.recoverable === false} onChange={onGoal} onError={onError} />}
    {live && <SubagentsBar state={state} onOpen={onOpenSubagents} />}
    {live && <RunStatus state={state} hideWaiting={hideWaitingStatus} onStop={onStop} />}
    {live && <QueuedCommands items={state.queued_commands} onCancel={onCancelQueued} />}
    {live ? <SessionMcpApproval state={state} /> : <ProjectMcpApproval projectId={state.session.project_id ?? null} />}
    {live ? <SessionHooksApproval state={state} />
      : <ProjectHooksApproval projectId={state.session.project_id ?? null} />}
    <PlanReady state={state} busy={busy} onStart={onStartPlan} onError={onError} />
  </>;
}
