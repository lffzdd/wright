import { useMemo } from "react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { isShellItem, shellCallFromTimeline, type ShellCall } from "../cards/ToolCard";

export const callRunning = (call: ShellCall) => call.phase === "running" || call.phase === "planned";
/** Waiting for the person to allow it. */
export const callWaiting = (call: ShellCall) => call.phase === "awaiting_approval";
export const callFailed = (call: ShellCall) => call.phase === "failed" || (call.code !== null && call.code !== 0);

export function callDuration({ durationMs: ms }: ShellCall): string {
  if (ms === null) return "";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

/** The session's own shell calls, newest first, and how to ask the agent about a failed one. */
export function useAgentCalls(state: ViewState, onAsk?: (text: string) => void) {
  const tr = useT();
  const timeline = state.timeline;
  // Without a command nothing ran: the model left it out, and the conversation shows that failure.
  const calls = useMemo(() => (timeline ?? []).filter(isShellItem).map(shellCallFromTimeline)
    .filter((call) => call.command).reverse(), [timeline]);
  const onFix = onAsk ? (call: ShellCall) => onAsk(tr("web.terminal.fix_prompt", {
    command: call.command, code: call.code ?? "?",
  })) : undefined;
  return { calls, onFix };
}
