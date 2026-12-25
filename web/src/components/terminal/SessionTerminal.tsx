import { useEffect, useRef } from "react";
import type { TerminalPanelState } from "../../app/useTerminalPanel";
import type { ViewState } from "../../types";
import { useAgentCalls } from "./agentCalls";
import { TerminalPanel } from "./TerminalPanel";
import { useUserShells } from "./useUserShells";

/** The terminal for the open session: its shell calls, and the project's own shells. */
export function SessionTerminal({ panel, projectId, state, onShow, onAsk, onCommandEnd }: {
  panel: TerminalPanelState;
  projectId: string | null;
  state: ViewState;
  onShow?: (callId: string) => void;
  /** Adds text to the composer. */
  onAsk?: (text: string) => void;
  /** A command typed in one of the shells ended; it may have changed files. */
  onCommandEnd?: () => void;
}) {
  const shells = useUserShells(projectId);
  const busy = shells.shells.some((shell) => shell.busy);
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !busy) onCommandEnd?.();
    wasBusy.current = busy;
  }, [busy, onCommandEnd]);
  const { calls, onFix } = useAgentCalls(state, onAsk);
  return <TerminalPanel panel={panel} shells={shells} calls={calls} onShow={onShow} onFix={onFix} />;
}
