import { useMemo } from "react";
import { useT } from "../../i18n";
import type { TerminalPanelState } from "../../app/useTerminalPanel";
import type { ViewState } from "../../types";
import { shellCallFromTimeline, type ShellCall } from "../cards/ToolCard";
import { TerminalPanel } from "./TerminalPanel";
import { useUserShells } from "./useUserShells";

/** The terminal for the open session: its shell calls, and the project's own shells. */
export function SessionTerminal({ panel, projectId, state, onShow, onAsk }: {
  panel: TerminalPanelState;
  projectId: string | null;
  state: ViewState;
  onShow?: (callId: string) => void;
  /** Adds text to the composer. */
  onAsk?: (text: string) => void;
}) {
  const tr = useT();
  const shells = useUserShells(projectId);
  const timeline = state.timeline;
  const calls = useMemo(() => (timeline ?? [])
    .filter((item) => item.kind === "shell" || item.name === "shell")
    .map(shellCallFromTimeline), [timeline]);
  const onFix = onAsk ? (call: ShellCall) => onAsk(tr("web.terminal.fix_prompt", {
    command: call.command, code: call.code ?? "?",
  })) : undefined;
  return <TerminalPanel panel={panel} shells={shells} calls={calls} onShow={onShow} onFix={onFix} />;
}
