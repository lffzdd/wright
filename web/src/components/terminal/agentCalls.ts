import { useMemo } from "react";
import { useT } from "../../i18n";
import { formatDuration } from "../../numbers";
import type { ViewState } from "../../types";
import { asRecord } from "../cards/values";
import { isShellItem, shellCallFromTimeline, type ShellCall } from "../cards/ToolCard";

export const callRunning = (call: ShellCall) => call.phase === "running" || call.phase === "planned";
/** Waiting for the person to allow it. */
export const callWaiting = (call: ShellCall) => call.phase === "awaiting_approval";
export const callFailed = (call: ShellCall) => call.phase === "failed" || (call.code !== null && call.code !== 0);

export function callDuration({ durationMs: ms }: ShellCall): string {
  return ms === null ? "" : formatDuration(ms);
}

/** Commands the agent left running that have ended since, by id, each with the code it failed with. */
function endedCommands(timeline: ViewState["timeline"]) {
  const codes = new Map<string, number | null>();
  for (const item of timeline ?? []) {
    const data = asRecord(asRecord(item.result)?.data);
    if (typeof data?.command_id !== "string" || data.terminal !== true) continue;
    codes.set(data.command_id, data.status === "failed" && typeof data.returncode === "number" ? data.returncode : null);
  }
  return codes;
}

/** The session's own shell calls, newest first, and how to ask the agent about a failed one. */
export function useAgentCalls(state: ViewState, onAsk?: (text: string) => void) {
  const tr = useT();
  const timeline = state.timeline;
  // Without a command nothing ran: the model left it out, and the conversation shows that failure.
  const calls = useMemo(() => (timeline ?? []).filter(isShellItem).map(shellCallFromTimeline)
    .filter((call) => call.command).reverse(), [timeline]);
  const { background_tasks: tasks, session: { active } } = state;
  const settled = useMemo(() => {
    const codes = endedCommands(timeline);
    const over = (id: string) => codes.has(id) || active === false || (tasks && !tasks.some((task) => task.id === id));
    return calls.map((call) => (call.backgroundId && over(call.backgroundId)
      ? { ...call, ended: true, code: codes.get(call.backgroundId) ?? call.code } : call));
  }, [calls, timeline, tasks, active]);
  const onFix = onAsk ? (call: ShellCall) => onAsk(tr("web.terminal.fix_prompt", {
    command: call.command, code: call.code ?? "?",
  })) : undefined;
  return { calls: settled, onFix };
}
