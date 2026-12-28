import { useRef, type ReactNode } from "react";
import type { MessageTarget, ViewState } from "../../types";
import { useAgentCalls } from "../terminal/agentCalls";
import { subagentCard, subagentIndex } from "../timeline/subagentIndex";
import type { InspectorTab } from "./panelTabs";
import { BackgroundCommands } from "./BackgroundCommands";
import { CommandActivity, SubagentActivity } from "./OverviewActivity";
import { SubagentPanel } from "./SubagentDetail";
import { TaskOverview } from "./TaskOverview";

/** The home of the panel: its cards, or one subagent's details in its place. */
export function OverviewPanel({
  state, live, changes, files, subagentId, onOpenSubagent, subagentBack, onTab, onShow, onAsk,
}: {
  state: ViewState;
  live: boolean;
  /** The cards that open the Changes and Files panels. */
  changes: ReactNode;
  files: ReactNode;
  subagentId: string | null;
  /** Null goes back to the overview. */
  onOpenSubagent: (taskId: string | null) => void;
  /** Contextual return target when a subagent was opened from another inspector tab. */
  subagentBack?: { label: string; onClick: () => void };
  onTab: (tab: InspectorTab) => void;
  /** Scrolls the conversation to a call. */
  onShow?: (target: MessageTarget) => void;
  /** Adds text to the composer. */
  onAsk?: (text: string) => void;
}) {
  const { calls: allCalls, onFix } = useAgentCalls(state, onAsk);
  const index = subagentIndex(state.agents, state.subagents, state.pending_interactions);
  const agents = [...index.values()].reverse();
  const show = (target: MessageTarget | undefined) => (onShow && target ? () => onShow(target) : undefined);
  const background = live || state.session.active !== false
    ? (state.background_tasks ?? []).filter((task) => task.kind === "command") : [];
  // One still running has its own card, with its address and Stop; the list below is for the rest.
  const runningIds = new Set(background.map((task) => task.id));
  const calls = allCalls.filter((call) => !call.backgroundId || !runningIds.has(call.backgroundId));
  const startedBy = (taskId: string) => allCalls.find((call) => call.backgroundId === taskId);
  // Kept here, so coming back from a subagent's details finds the list where it was.
  const agentScroll = useRef(0);
  return <SubagentPanel state={state} taskId={subagentId} onOpen={onOpenSubagent} back={subagentBack} onAsk={onAsk}
    onShow={onShow && ((callId, agentTaskId) => onShow({ callId, agentTaskId }))}>
    <TaskOverview state={state} live={live} changes={changes} files={files} onTab={onTab}
      activity={agents.length + calls.length + background.length > 0 && <>
        {background.length > 0 && <BackgroundCommands sessionId={state.session.session_id} tasks={background}
          locate={(task) => { const call = startedBy(task.id); return show(call && { callId: call.callId }); }} />}
        {agents.length > 0 && <SubagentActivity agents={agents} scroll={agentScroll} onOpen={onOpenSubagent}
          locate={(agent) => show(subagentCard(index, agent))} />}
        {calls.length > 0 && <CommandActivity calls={calls} onFix={onFix}
          locate={(call) => show({ callId: call.callId })} />}
      </>} />
  </SubagentPanel>;
}
