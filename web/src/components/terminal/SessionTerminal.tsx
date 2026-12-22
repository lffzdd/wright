import type { TerminalPanelState } from "../../app/useTerminalPanel";
import type { ViewState } from "../../types";
import { useAgentCalls } from "./agentCalls";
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
  const shells = useUserShells(projectId);
  const { calls, onFix } = useAgentCalls(state, onAsk);
  return <TerminalPanel panel={panel} shells={shells} calls={calls} onShow={onShow} onFix={onFix} />;
}
