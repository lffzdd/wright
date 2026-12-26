import { useT } from "../../i18n";
import type { ShellCall } from "../cards/ToolCard";
import { confirmDialog } from "../ui/dialogs";
import { AgentCommands } from "./AgentCommands";
import type { UserShells } from "./useUserShells";

/** What the agent ran, and why the person's own shells are missing when they are. */
export function AgentTab({ shells, calls, onShow, onFix, onRun }: {
  shells: UserShells;
  calls: ShellCall[];
  onShow?: (callId: string) => void;
  onFix?: (call: ShellCall) => void;
  onRun: (command: string) => void;
}) {
  const tr = useT();
  return <div className="terminal-agent">
    {shells.error && <p className="form-error" role="alert">{shells.error}</p>}
    {shells.available === false && shells.reason && <p className="hint terminal-unavailable">
      {tr("web.terminal.unavailable", { reason: shells.reason })}</p>}
    <AgentCommands calls={calls} onShow={onShow} onFix={onFix} onRun={shells.available ? onRun : undefined} />
  </div>;
}

/** Closing a shell ends it, so one that is at work asks first. */
export function mayCloseShell(shell: UserShells["shells"][number], tr: ReturnType<typeof useT>): Promise<boolean> {
  if (!shell.busy) return Promise.resolve(true);
  return confirmDialog({ title: tr("web.terminal.close_busy_confirm", { name: shell.title }), danger: true });
}
