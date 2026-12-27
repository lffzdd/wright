import { CaretDown, GitBranch } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";
import { MenuButton, type MenuEntry } from "../ui/Menu";
import { PanelIcon, SidebarIcon } from "../ui/chromeIcons";
import { HeaderTitle } from "./HeaderTitle";
import { TakeConversation } from "./TakeConversation";

/** Sidebar toggle with an amber dot when a collapsed session list has background approvals waiting. */
export function RailToggle({ expanded, compact, waitingCount, shortcut, onToggle }: {
  expanded: boolean; compact: boolean; waitingCount: number; shortcut?: string; onToggle: () => void;
}) {
  const tr = useT();
  const alert = !expanded && waitingCount > 0;
  const base = tr(expanded ? "web.close_sessions" : "web.open_sessions");
  const label = alert ? `${base} · ${tr("web.rail_bg_waiting", { count: waitingCount })}` : base;
  const defaultTip = shortcut ? tr("web.toggle_sessions_shortcut", { key: shortcut }) : tr("web.toggle_sessions_title");
  const tip = alert ? label : defaultTip;
  return <button type="button"
    className={`icon-button rail-toggle${expanded && !compact ? " on" : ""}${alert ? " has-alert" : ""}`}
    onClick={onToggle} aria-label={label} aria-expanded={expanded} data-tip={tip} data-tip-pos="bottom">
    <SidebarIcon />
    {alert && <span className="rail-alert-dot" aria-hidden="true" />}
  </button>;
}

/** The checked-out branch and every uncommitted file there; `null` is unknown and shows no number. */
export function BranchChip({ branch, uncommitted, menu }: {
  branch: string; uncommitted: number | null;
  /** What can be done with the directory the session works in. */
  menu?: MenuEntry[];
}) {
  const tr = useT();
  if (!branch) return null;
  const contents = <>
    <GitBranch size={12} /><span title={branch}>{branch}</span>
    {uncommitted ? <span className="dirty" title={tr("web.uncommitted_help")}>
      {tr("web.uncommitted", { count: uncommitted })}</span> : null}
  </>;
  if (!menu) return <span className="branch-pill chip">{contents}</span>;
  return <MenuButton className="branch-pill chip" label={tr("web.move.menu", { branch })} align="start" wide items={menu}>
    {contents}<CaretDown size={10} weight="bold" /></MenuButton>;
}

const FINISHED = new Set(["completed", "failed", "cancelled", "interrupted"]);
const ACTIVE = new Set(["waiting", "waiting-input", "queued", "cancelling", "failed"]);

/** The run state class for the top bar, most urgent first. */
function statusClassOf(state: ViewState): string {
  const execution = state.session.execution ?? state.session.status;
  const agent = state.session.agent_status;
  if (state.pending_interactions.length) return "waiting";
  if (execution === "waiting_for_input") return "waiting-input";
  if (execution === "queued" || execution === "cancelling") return execution;
  // How the turn before it ended says nothing about the one that runs.
  if (execution === "running") return "running";
  if (execution === "failed" || agent === "failed") return "failed";
  if (execution === "cancelled" || agent === "cancelled") return "cancelled";
  if (execution === "completed" || agent === "completed") return "completed";
  return "";
}

const PILL_CLASS: Record<string, string> = { "waiting-input": "waiting", queued: "waiting" };

/**
 * Idle and finished turns are already visible in the sidebar, and what a running one does
 * above the message box; the top bar only speaks up when something needs attention.
 */
function StatusPill({ state }: { state: ViewState }) {
  const tr = useT();
  const statusClass = statusClassOf(state);
  const connection = state.connection;
  const lost = connection === "disconnected" || connection === "reconnecting";
  const visible = ACTIVE.has(statusClass) || lost;
  if (!visible) return null;
  const execution = state.session.execution ?? state.session.status;
  const agent = state.session.agent_status;
  const displayStatus = execution === "idle" && agent && FINISHED.has(agent) ? agent : execution;
  let text = tr(`web.connection.${connection}`);
  const [pending] = state.pending_interactions;
  if (lost) text = tr(`web.connection.${connection}`);
  else if (pending) text = tr(pending.kind === "ask_user" ? "web.run.waiting_answer" : "web.permission_required");
  else if (displayStatus) text = tr(`web.status.${displayStatus}`);
  return <span className={`top-agent-state run-pill ${lost ? "waiting" : PILL_CLASS[statusClass] ?? statusClass}`} role="status">
    <span className="dot" />{text}
  </span>;
}

export function ConversationHeader({
  state, title, projectName, railToggle, branchChip, onBeginRename, onRename, inspector,
}: {
  state: ViewState;
  title: string;
  projectName: string;
  railToggle: ReactNode;
  branchChip: ReactNode;
  onBeginRename: () => void;
  onRename: (title: string) => void;
  /** Absent while no session is selected. */
  inspector?: { shown: boolean; toggle: () => void; shortcut?: string };
}) {
  const tr = useT();
  const inspectorLabel = inspector?.shortcut
    ? tr(inspector.shown ? "web.close_inspector_shortcut" : "web.open_inspector_shortcut", { key: inspector.shortcut })
    : tr(inspector?.shown ? "web.close_inspector" : "web.open_inspector");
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
      <TakeConversation title={title} timeline={state.timeline || []} />
      {inspector && <button type="button" className={`icon-button${inspector.shown ? " on" : ""}`}
        aria-label={inspectorLabel} aria-expanded={inspector.shown} aria-controls="workspace-inspector"
        data-tip={inspectorLabel} data-tip-pos="bottom" onClick={inspector.toggle}><PanelIcon /></button>}
    </div>
  </header>;
}
