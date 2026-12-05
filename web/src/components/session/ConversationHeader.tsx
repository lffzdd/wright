import { GitBranch } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { downloadText } from "../../app/browser";
import { useT } from "../../i18n";
import { isShellItem } from "../cards/ToolCard";
import type { ViewState } from "../../types";
import { CopyIcon, PanelIcon, ShareIcon } from "../ui/chromeIcons";
import { Icon } from "../ui/Icon";
import { HeaderTitle } from "./HeaderTitle";
import { conversationMarkdown, markdownFileName } from "./session";

export function BranchChip({ branch, dirty }: { branch: string; dirty: number }) {
  const tr = useT();
  if (!branch) return null;
  return <span className="branch-pill chip" title={branch}>
    <GitBranch size={12} /><span>{branch}</span>
    {dirty > 0 ? <span className="dirty">{tr("web.uncommitted", { count: dirty })}</span> : null}
  </span>;
}

const FINISHED = new Set(["completed", "failed", "cancelled", "interrupted"]);
const ACTIVE = new Set(["waiting", "waiting-input", "queued", "cancelling", "failed", "running"]);

/** The run state class for the top bar, most urgent first. */
function statusClassOf(state: ViewState): string {
  const execution = state.session.execution ?? state.session.status;
  const agent = state.session.agent_status;
  if (state.pending_interactions.length) return "waiting";
  if (execution === "waiting_for_input") return "waiting-input";
  if (execution === "queued" || execution === "cancelling") return execution;
  if (execution === "failed" || agent === "failed" || agent === "interrupted") return "failed";
  if (execution === "cancelled" || agent === "cancelled") return "cancelled";
  if (execution === "completed" || agent === "completed") return "completed";
  return execution === "running" ? "running" : "";
}

const PILL_CLASS: Record<string, string> = { "waiting-input": "waiting", queued: "waiting" };

/**
 * Idle and finished turns are already visible in the sidebar; the top bar only
 * speaks up when something is happening.
 */
function StatusPill({ state }: { state: ViewState }) {
  const tr = useT();
  const statusClass = statusClassOf(state);
  const connection = state.connection;
  const visible = ACTIVE.has(statusClass) || connection === "disconnected" || connection === "reconnecting";
  if (!visible) return null;
  const execution = state.session.execution ?? state.session.status;
  const agent = state.session.agent_status;
  const displayStatus = execution === "idle" && agent && FINISHED.has(agent) ? agent : execution;
  let text = tr(`web.connection.${connection}`);
  if (state.pending_interactions.length) text = tr("web.permission_required");
  else if (displayStatus) text = tr(`web.status.${displayStatus}`);
  return <span className={`top-agent-state run-pill ${PILL_CLASS[statusClass] ?? statusClass}`} role="status">
    <span className="dot" />{text}
  </span>;
}

export function ConversationHeader({
  state, title, projectName, railToggle, branchChip, onBeginRename, onRename,
  terminalOpen, toggleTerminal, shellBusy = false, inspector,
}: {
  state: ViewState;
  title: string;
  projectName: string;
  railToggle: ReactNode;
  branchChip: ReactNode;
  onBeginRename: () => void;
  onRename: (title: string) => void;
  terminalOpen: boolean;
  toggleTerminal: () => void;
  /** A command is running in one of the person's own shells. */
  shellBusy?: boolean;
  /** Absent while no session is selected. */
  inspector?: { shown: boolean; toggle: () => void };
}) {
  const tr = useT();
  const timeline = state.timeline || [];
  const copy = () => {
    navigator.clipboard?.writeText(conversationMarkdown(title, timeline, tr)).catch(() => undefined);
  };
  const exportFile = () => {
    if (!timeline.some((item) => item.kind === "text" && item.text?.trim())) return;
    downloadText(markdownFileName(title), conversationMarkdown(title, timeline, tr));
  };
  // While the terminal is hidden, a dot says a command (the agent's or the person's) is still running.
  const agentBusy = timeline.some((item) => isShellItem(item) && item.phase === "running");
  const busy = !terminalOpen && (agentBusy || shellBusy);
  const inspectorLabel = tr(inspector?.shown ? "web.close_inspector" : "web.open_inspector");
  return <header className="conversation-head topbar">
    {railToggle}
    <div className="task-heading crumbs">
      <span className="head-crumb repo" title={projectName}>{projectName}</span>
      <span className="head-sep sep" aria-hidden="true">/</span>
      <HeaderTitle key={state.session.session_id} value={title} hint={tr("web.rename_click")}
        onBegin={onBeginRename} onCommit={onRename} />
      {branchChip}
    </div>
    <span className="spacer" />
    <div className="task-status">
      <StatusPill state={state} />
      <button type="button" className="icon-button" aria-label={tr("web.copy_conversation")}
        title={tr("web.copy_conversation")} onClick={copy}><CopyIcon /></button>
      <button type="button" className="icon-button" aria-label={tr("web.export_conversation")}
        title={tr("web.export_conversation")} onClick={exportFile}><ShareIcon /></button>
      <button type="button" className={`icon-button terminal-toggle${terminalOpen ? " on" : ""}${busy ? " busy" : ""}`}
        aria-label={tr(busy ? "web.terminal.title_busy" : "web.terminal.title")} aria-expanded={terminalOpen}
        onClick={toggleTerminal}><Icon name="terminal" /></button>
      {inspector && <button type="button" className={`icon-button${inspector.shown ? " on" : ""}`}
        aria-label={inspectorLabel} aria-expanded={inspector.shown} aria-controls="workspace-inspector"
        title={inspectorLabel} onClick={inspector.toggle}><PanelIcon /></button>}
    </div>
  </header>;
}
