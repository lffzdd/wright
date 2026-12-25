import { useRef } from "react";
import type { MessageTarget, ViewState } from "../../types";
import { useAgentCalls } from "../terminal/agentCalls";
import { subagentCard, subagentIndex } from "../timeline/subagentIndex";
import type { InspectorTab } from "./InspectorTabs";
import { BackgroundCommands } from "./BackgroundCommands";
import { CommandActivity, SubagentActivity } from "./OverviewActivity";
import { SubagentPanel } from "./SubagentDetail";
import { TaskOverview, type OverviewRow } from "./TaskOverview";

/** The Overview tab: the overview, or one subagent's details in its place. */
export function OverviewPanel({ state, live, rows, subagentId, onOpenSubagent, onTab, onShow, onAsk }: {
  state: ViewState;
  live: boolean;
  rows: OverviewRow[];
  subagentId: string | null;
  /** Null goes back to the overview. */
  onOpenSubagent: (taskId: string | null) => void;
  onTab: (tab: InspectorTab) => void;
  /** Scrolls the conversation to a call. */
  onShow?: (target: MessageTarget) => void;
  /** Adds text to the composer. */
  onAsk?: (text: string) => void;
}) {
  const { calls, onFix } = useAgentCalls(state, onAsk);
  const index = subagentIndex(state.agents, state.subagents, state.pending_interactions);
  const agents = [...index.values()].reverse();
  const show = (target: MessageTarget | undefined) => (onShow && target ? () => onShow(target) : undefined);
  const background = live || state.session.active !== false
    ? (state.background_tasks ?? []).filter((task) => task.kind === "command") : [];
  // Kept here, so coming back from a subagent's details finds the list where it was.
  const agentScroll = useRef(0);
  return <SubagentPanel state={state} taskId={subagentId} onOpen={onOpenSubagent}
    onShow={onShow && ((callId, agentTaskId) => onShow({ callId, agentTaskId }))}>
    <TaskOverview state={state} live={live} rows={rows} onTab={onTab}
      activity={agents.length + calls.length + background.length > 0 && <>
        {background.length > 0 && <BackgroundCommands sessionId={state.session.session_id} tasks={background} />}
        {agents.length > 0 && <SubagentActivity agents={agents} scroll={agentScroll} onOpen={onOpenSubagent}
          locate={(agent) => show(subagentCard(index, agent))} />}
        {calls.length > 0 && <CommandActivity calls={calls} onFix={onFix}
          locate={(call) => show({ callId: call.callId })} />}
      </>} />
  </SubagentPanel>;
}
