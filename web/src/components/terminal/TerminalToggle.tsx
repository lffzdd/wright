import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { isShellItem } from "../cards/ToolCard";
import { Icon } from "../ui/Icon";

/** Opens and closes the terminal; the header and the side panel each have one. */
export function TerminalToggle({ state, open, shellBusy = false, onToggle }: {
  state: ViewState;
  open: boolean;
  /** A command is running in one of the person's own shells. */
  shellBusy?: boolean;
  onToggle: () => void;
}) {
  const tr = useT();
  // While the terminal is hidden, a dot says a command (the agent's or the person's) is still running.
  const agentBusy = state.timeline?.some((item) => isShellItem(item) && item.phase === "running");
  const busy = !open && (agentBusy || shellBusy);
  const label = tr(busy ? "web.terminal.title_busy" : "web.terminal.title");
  return <button type="button" className={`icon-button terminal-toggle${open ? " on" : ""}${busy ? " busy" : ""}`}
    aria-label={label} title={label} aria-expanded={open} onClick={onToggle}><Icon name="terminal" /></button>;
}
