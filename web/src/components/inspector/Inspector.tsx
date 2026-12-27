import {
  useEffect, useEffectEvent, useRef, useState,
  type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent,
} from "react";
import { api } from "../../api";
import type { Shortcut } from "../../app/shortcuts";
import type { RequestedTab } from "../../app/useFocusRequests";
import { useT } from "../../i18n";
import type { MessageTarget, ViewState } from "../../types";
import { FileContext } from "../code/openFile";
import { useSessionFiles } from "../code/useFileResolver";
import { InspectorPermissionActivity } from "../permissions/InspectorPermissionActivity";
import { PermissionsPanel } from "../permissions/permissions";
import { useAgentCalls } from "../terminal/agentCalls";
import { AgentTab } from "../terminal/AgentTab";
import { ShellView } from "../terminal/ShellView";
import { useTerminalTabs, type PanelTerminal } from "../terminal/useTerminalTabs";
import { trapTabKey } from "../ui/keyboard";
import { followPointer } from "../ui/pointerDrag";
import { SideList } from "../side/SideList";
import { SidePanel } from "../side/SidePanel";
import { useSidePanels } from "../side/useSidePanels";
import { ChangesPanel } from "./ChangesPanel";
import { ContextPanel } from "./ContextPanel";
import { FilePreview } from "./FilePreview";
import { FilesPanel, isWorkUse } from "./FilesPanel";
import { InspectorTabs } from "./InspectorTabs";
import { OverviewPanel } from "./OverviewPanel";
import { ChangesCard, FilesCard } from "./PanelCards";
import { clampSplit, SPLIT_DEFAULT, SplitBar } from "./SplitBar";
import { mergeAccessed, normalizeRoot, projectRelative } from "./filesModel";
import { PagePane } from "./PagePane";
import { filePathOf, pageUrlOf, panelDomId, shellIdOf, sideIdOf, type InspectorTab, type TabId } from "./panelTabs";
import { useInspectorTabs } from "./useInspectorTabs";
import { useContextLoaders, useGrants, useUncommitted } from "./usePanelData";
import { usePanelTabItems } from "./usePanelTabItems";
import { useSessionResume } from "./useSessionResume";
import { useWorkspaceFiles } from "./useWorkspaceFiles";

export type { InspectorTab };
export { shortTime } from "./TaskOverview";
export { projectRelative };

export type InspectorView = {
  /** Told what is shown: the active tab, the one under it, and which session owns them. */
  onTab: (tab: TabId, lower: TabId | null, owner?: string) => void;
  splitRatio: number;
  onSplitRatio: (ratio: number) => void;
};

/** These keep their place once shown (scroll, open folders, context drill-down, filters, shell screen). */
const staysMounted = (id: TabId) => id === "files" || id === "changes"
  || id === "context" || id === "permissions" || id.includes(":");

type JumpOrigin = {
  from: TabId;
  to: TabId;
  createdFilesTab?: boolean;
  prevFilePath?: string;
};

export function Inspector({
  onPermissionSettings, respondToApproval, state, sessionId, open, narrow = false, focusPath = null, focusLine,
  focusRequest = 0, tabRequest, subagentRequest, close, onResume, onFeedback, onCommand, onReference, showCall,
  showMessage, terminal = null, keepTerminalTabs = false, onTerminal, uncommitted = null, onFilesChanged, view,
  shortcuts,
}: {
  onPermissionSettings?: () => void;
  respondToApproval?: (id: string, answer: unknown) => Promise<boolean>;
  state: ViewState;
  sessionId: string;
  open: boolean;
  narrow?: boolean;
  focusPath?: string | null;
  focusLine?: number;
  focusRequest?: number;
  tabRequest?: { tab: RequestedTab; request: number };
  /** A subagent to show in place of the cards; a new `request` repeats it. */
  subagentRequest?: { taskId: string; request: number } | null;
  close: () => void;
  onResume?: () => Promise<unknown>;
  onFeedback?: (feedback: string) => void;
  onCommand?: (command: string) => void;
  onReference?: (path: string, lines?: string) => void;
  showCall?: (callId: string) => void;
  showMessage?: (target: MessageTarget) => void;
  /** Set while the terminal sits here, each shell in a tab. */
  terminal?: PanelTerminal | null;
  /** True while a compact viewport temporarily moves the terminal below without forgetting side-panel tabs. */
  keepTerminalTabs?: boolean;
  /** Opens the terminal where it is, when that is not here. */
  onTerminal?: () => void;
  /** Uncommitted files in the session's directory, the header's own number; null when unknown. */
  uncommitted?: number | null;
  /** The Changes panel found or made changes the count does not have yet. */
  onFilesChanged?: () => void;
  view?: InspectorView;
  /** Shortcuts the person changed. */
  shortcuts?: Partial<Record<Shortcut, string>>;
}) {
  const tr = useT();
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open || !narrow) return;
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.querySelector<HTMLButtonElement>(".inspector-head button")?.focus();
    return () => {
      if (previous?.isConnected) previous.focus();
      else document.querySelector<HTMLButtonElement>('button[aria-controls="workspace-inspector"]')?.focus();
    };
  }, [open, narrow]);
  const tabs = useInspectorTabs(sessionId, view?.onTab);
  const { active, lower, show } = tabs;
  const sides = useSidePanels(sessionId, tabs);
  const shells = useTerminalTabs(terminal, tabs, keepTerminalTabs);
  const { calls, onFix } = useAgentCalls(state, onFeedback);
  const [subagentId, setSubagentId] = useState<string | null>(null);
  const [jumpOrigin, setJumpOrigin] = useState<JumpOrigin | null>(null);
  // Other parts of the window (the header's context meter) can ask for a tab.
  const answerRequest = useEffectEvent((tab: RequestedTab) => {
    setJumpOrigin(null);
    if (tab === "terminal") shells.show();
    else if (tab === "leave-terminal") tabs.leaveTerminal();
    else if (tab === "aside") sides.show();
    else if (sideIdOf(tab) !== null) sides.show(tab);
    else {
      show(tab);
      if (tab === "task") setSubagentId(null);
    }
  });
  const requestedTab = tabRequest?.tab;
  const tabRequestId = tabRequest?.request;
  useEffect(() => { if (requestedTab) answerRequest(requestedTab); }, [requestedTab, tabRequestId]);
  const openSubagentRequest = useEffectEvent((taskId: string) => {
    if (active !== "task") setJumpOrigin({ from: active, to: "task" });
    setSubagentId(taskId);
    show("task");
  });
  useEffect(() => { if (subagentRequest) openSubagentRequest(subagentRequest.taskId); }, [subagentRequest]);
  const [splitRatio, setSplitRatioState] = useState(view?.splitRatio ?? SPLIT_DEFAULT);
  const setSplitRatio = (next: number | ((current: number) => number)) => {
    setSplitRatioState((current) => {
      const resolved = typeof next === "function" ? next(current) : next;
      view?.onSplitRatio(resolved);
      return resolved;
    });
  };
  const panesRef = useRef<HTMLDivElement>(null);
  const [everOpen, setEverOpen] = useState(open);
  if (open && !everOpen) setEverOpen(true);
  // Closed from the start, the panel reads nothing.
  const shows = (id: TabId) => (active === id || lower === id) && (everOpen || id === "task");
  const [mounted, setMounted] = useState<TabId[]>([]);
  const kept = [...mounted.filter((id) => tabs.open.includes(id)),
    ...tabs.open.filter((id) => staysMounted(id) && shows(id) && !mounted.includes(id))];
  if (kept.join("\n") !== mounted.join("\n")) setMounted(kept);
  const splitDragCleanup = useRef<(() => void) | null>(null);
  useEffect(() => () => { splitDragCleanup.current?.(); }, []);
  const startSplitDrag = (event: ReactPointerEvent<HTMLElement>) => {
    const panes = panesRef.current;
    if (!panes || event.button !== 0) return;
    event.preventDefault();
    splitDragCleanup.current?.();
    const rect = panes.getBoundingClientRect();
    splitDragCleanup.current = followPointer("inspector-split-resizing", (moveEvent) => {
      if (rect.height > 0) setSplitRatio(clampSplit((moveEvent.clientY - rect.top) / rect.height));
    });
  };
  const [changesFocus, setChangesFocus] = useState<{ path: string; request: number } | null>(null);
  const [filePath, setFilePath] = useState("");
  useEffect(() => {
    if (!filePath || active !== "files") return;
    const body = panelRef.current?.querySelector<HTMLElement>("#inspector-panel-files");
    if (body) body.scrollTop = 0;
  }, [filePath, active, focusRequest]);
  const historyOnly = !state.session.active;
  const recoverable = state.session.recoverable !== false;
  const resumeStatus = useSessionResume(
    historyOnly && recoverable && [...tabs.open].some((id) => (id === "changes" || id === "permissions" || sideIdOf(id) !== null) && shows(id)), recoverable ? onResume : undefined);
  const { historyProjectId, canReadFiles, readTree, readFile, searchFiles, readChanges } =
    useWorkspaceFiles(sessionId, historyOnly, {
      root: state.session.execution_root, ownerId: state.session.project_id, recoverable: state.session.recoverable,
    });
  const loaders = useContextLoaders(sessionId);
  const files = useSessionFiles(state);
  const { grants, setGrants, error: permissionsError } = useGrants(sessionId, state, shows("permissions"));
  // A history session has no runtime; its project's git status still marks the tree.
  const [changes, setChanges] = useUncommitted({ sessionId, state, uncommitted, readChanges,
    readable: !historyOnly || Boolean(historyProjectId),
    watched: open && !shows("changes") && (shows("task") || shows("files")) });
  const execution = state.session.execution ?? state.session.status;
  const livePlan = state.session.active && state.connection === "connected"
    && ["running", "waiting_for_input"].includes(execution);
  useEffect(() => { setFilePath(""); setChangesFocus(null); setJumpOrigin(null); }, [sessionId]);
  const executionRoot = state.session.execution_root;
  const jumpTo = (to: TabId, extra?: Omit<JumpOrigin, "from" | "to">) => {
    if (active !== to) setJumpOrigin({ from: active, to, ...extra });
    show(to);
  };
  /** Shows a file: in its own tab when it has one, or else in the Files tab until the next one. */
  const showFile = (path: string) => {
    if (tabs.open.includes(`file:${path}`)) { jumpTo(`file:${path}`); return; }
    const createdFilesTab = !tabs.open.includes("files");
    const prevFilePath = filePath;
    setFilePath(path);
    if (active !== "files") jumpTo("files", { createdFilesTab, prevFilePath });
    else show("files");
  };
  const closePreviewFile = () => {
    if (jumpOrigin?.to === "files") {
      const origin = jumpOrigin;
      setJumpOrigin(null);
      if (origin.createdFilesTab) {
        setFilePath("");
        tabs.close("files");
        if (tabs.open.includes(origin.from)) show(origin.from);
        return;
      }
      setFilePath(origin.prevFilePath ?? "");
      if (tabs.open.includes(origin.from)) { show(origin.from); return; }
    }
    setFilePath("");
  };
  const keepFile = (path: string) => {
    const replaceTemp = jumpOrigin?.to === "files" && jumpOrigin.createdFilesTab;
    setJumpOrigin(null);
    if (replaceTemp) tabs.replace("files", `file:${path}`);
    else show(`file:${path}`);
    setFilePath("");
  };
  // A later change of root alone does not switch tabs.
  const openFocusedFile = useEffectEvent((path: string) => showFile(projectRelative(path, executionRoot) ?? path));
  useEffect(() => { if (focusPath) openFocusedFile(focusPath); }, [focusPath, sessionId, focusRequest]);
  const breakdown = state.context_breakdown;
  const { files: accessedFiles, counts: accessCounts } = mergeAccessed(state.accessed_files ?? [], executionRoot);
  const projectName = normalizeRoot(executionRoot ?? "").split("/").pop() ?? "";
  const workFiles = accessedFiles.filter(isWorkUse).length;
  const panes = usePanelTabItems({
    tabs, sides, terminal: terminal && shells, onTerminal, onMoveTerminal: terminal?.onMoveOut, filePath,
    keepFile, uncommitted: uncommitted ?? 0, changes, shortcuts });
  const closeTab = (id: TabId) => {
    const shell = shellIdOf(id);
    if (shell !== null && shells.shells.shells.some((item) => item.terminal_id === shell)) {
      shells.close(shell);
      return;
    }
    const side = sideIdOf(id);
    if (side === null) tabs.close(id);
    else sides.close(side);
    if (id === "files") setFilePath("");
    if (jumpOrigin && (jumpOrigin.to === id || jumpOrigin.from === id)) setJumpOrigin(null);
  };
  /** Chosen again, the overview goes back from a subagent's details. */
  const chooseTab = (id: TabId) => {
    setJumpOrigin(null);
    if (id === "task" && active === "task") setSubagentId(null);
    show(id);
  };
  // In a split the active pane sits on top and the other below the bar.
  const pane = (id: TabId, className = "inspector-body in-body") => {
    const share = lower === id ? 1 - splitRatio : splitRatio;
    return {
      className: `${className}${lower === id ? " inspector-pane-secondary" : ""}`,
      role: "tabpanel", id: panelDomId(id), hidden: !shows(id),
      "aria-label": panes.items.find((item) => item.id === id)?.label,
      style: lower ? { order: lower === id ? 3 : 1, flexGrow: share } : undefined,
    };
  };
  const focusedFile = focusPath ? projectRelative(focusPath, state.session.execution_root) ?? focusPath : null;
  const openChanges = (path: string) => {
    setChangesFocus((current) => ({ path, request: (current?.request ?? 0) + 1 }));
    jumpTo("changes");
  };
  const tabLabel = (id: TabId) => panes.items.find((item) => item.id === id)?.label ?? "";
  const subagentBack = jumpOrigin?.to === "task" && jumpOrigin.from !== "task" && tabs.open.includes(jumpOrigin.from)
    ? {
      label: tabLabel(jumpOrigin.from),
      onClick: () => { const target = jumpOrigin.from; setSubagentId(null); setJumpOrigin(null); show(target); },
    } : undefined;
  const changesFromFile = jumpOrigin?.to === "changes"
    && (jumpOrigin.from === "files" || jumpOrigin.from.startsWith("file:"))
    && tabs.open.includes(jumpOrigin.from);
  const changesBack = changesFromFile ? {
    label: filePathOf(jumpOrigin.from)?.split("/").pop() || filePath.split("/").pop() || tr("web.tab.files"),
    onClick: () => { const target = jumpOrigin.from; setJumpOrigin(null); show(target); },
  } : undefined;
  const fileProps = { readFile, showCall, openChanges, onReference, canRead: canReadFiles };
  const executionBusy = (state.session.execution !== "idle" && state.session.execution !== undefined)
    || state.pending_interactions.length > 0;
  // As a narrow-screen dialog, Tab cycles inside the panel.
  const trapFocus = (event: ReactKeyboardEvent<HTMLElement>) => {
    if (open && narrow) trapTabKey(panelRef.current, event);
  };
  const lowerItem = lower && panes.items.find((item) => item.id === lower);
  return <aside id="workspace-inspector" ref={panelRef} inert={!open} aria-hidden={!open || undefined}
    role={narrow ? "dialog" : undefined} aria-modal={narrow || undefined} aria-label={tr("web.inspector")}
    className={`inspector ${open ? "" : "is-closed"} ${narrow ? "narrow-open" : ""}`} onKeyDown={trapFocus}>
    <div className="inspector-inner in-inner">
    <InspectorTabs items={panes.items} active={active} lower={lower} open={open} onShow={chooseTab} onClose={closeTab}
      onSplit={tabs.split} add={panes.add} below={panes.below} onClosePanel={close} />
    <FileContext.Provider value={files}><div ref={panesRef} className={`inspector-panes${lower ? " split" : ""}`}>
    {shows("task") && <div {...pane("task", "inspector-pane")} id={undefined}>
      <OverviewPanel state={state} live={livePlan} subagentId={subagentId}
        onOpenSubagent={(next) => { if (!next) setJumpOrigin(null); setSubagentId(next); }}
        subagentBack={subagentBack} onTab={show} onShow={showMessage} onAsk={onFeedback}
        changes={<ChangesCard changes={changes} uncommitted={uncommitted} onOpen={() => show("changes")}
          onFile={openChanges} />}
        files={<><SideList sides={sides.list} onOpen={(id) => sides.show(`aside:${id}`)} onDelete={sides.remove} />
          <FilesCard used={workFiles} onOpen={() => show("files")} /></>} />
    </div>}
    {/* These stay in place and only their order and size change, so none is drawn anew. */}
    {kept.includes("files") && <div {...pane("files")}>
      <FilesPanel sessionKey={sessionId} canReadFiles={canReadFiles}
        historyOnly={historyOnly} accessedFiles={accessedFiles} readTree={readTree}
        readFile={readFile} searchFiles={searchFiles} filePath={filePath}
        focusLine={filePath === focusedFile ? focusLine : undefined}
        openFile={setFilePath} onCloseFile={closePreviewFile} onKeep={keepFile} changes={changes ?? []}
        accessCounts={accessCounts} projectName={projectName} projectRoot={executionRoot ?? undefined}
        openChanges={openChanges} showCall={showCall} onReference={onReference} />
    </div>}
    {kept.includes("changes") && <div {...pane("changes")}>
      {historyOnly
        ? resumeStatus ?? <p className="hint">{tr("web.inspector_history_changes")}</p>
        : <ChangesPanel sessionId={sessionId} state={state} onWorkingChanges={setChanges}
          uncommitted={open && shows("changes") ? uncommitted : null} onChanged={onFilesChanged}
          onFeedback={onFeedback} focus={changesFocus} onOpenFile={showFile} back={changesBack} />}
    </div>}
    {kept.map((id) => {
      const path = filePathOf(id);
      if (path === null) return null;
      return <div key={id} {...pane(id, "inspector-body in-body file-pane")}>
        <FilePreview {...fileProps} path={path} takesFocus={tabs.touched}
          focusLine={path === focusedFile ? focusLine : undefined}
          status={changes?.find((item) => item.path === path)?.status}
          usage={accessedFiles.find((item) => item.path === path && item.access !== "list")} />
      </div>;
    })}
    {kept.map((id) => {
      const url = pageUrlOf(id);
      if (url === null) return null;
      return <div key={id} {...pane(id, "inspector-body in-body page-pane")}>
        <PagePane url={url} shown={open && shows(id)} takesFocus={tabs.touched}
          onOpen={(next) => tabs.replace(id, `page:${next}`)}
          ports={(state.background_tasks ?? []).flatMap((task) => task.ports)} />
      </div>;
    })}
    {shells.shells.shells.map((shell) => {
      const id: TabId = `shell:${shell.terminal_id}`;
      if (!kept.includes(id)) return null;
      return <div key={id} {...pane(id, "inspector-pane")}>
        <ShellView shell={shell} active={open && shows(id)} takesFocus={tabs.touched}
          input={shells.inputs[shell.terminal_id] ?? null}
          onEnded={(code) => shells.shells.ended(shell.terminal_id, code)}
          onBusy={(busy) => shells.shells.setBusy(shell.terminal_id, busy)} />
      </div>;
    })}
    {shows("agent") && <div {...pane("agent", "inspector-pane")}>
      <AgentTab shells={shells.shells} calls={calls} onShow={showCall} onFix={onFix} onRun={shells.run} />
    </div>}
    {kept.includes("permissions") && <div {...pane("permissions")}>
      {historyOnly ? resumeStatus ?? <p className="hint">{tr("web.inspector_history_permissions")}</p> : <>
      {permissionsError && <p className="form-error" role="alert">{permissionsError}</p>}
      <PermissionsPanel sessionId={sessionId} grants={grants} update={setGrants}
        interactionMode={grants?.interaction_mode ?? state.session.interaction_mode ?? "agent"}
        permissionMode={state.session.permission_mode ?? "default"}
        executionMode={state.session.execution_mode ?? "sandbox"}
        onPermissionSettings={onPermissionSettings}
        activity={<InspectorPermissionActivity state={state} sessionId={sessionId} respond={respondToApproval}
          onShow={showMessage && ((callId, agentTaskId) => showMessage({ callId, agentTaskId }))} />}
        executionBusy={executionBusy}
      />
      </>}
    </div>}
    {kept.map((id) => {
      const sideId = sideIdOf(id);
      if (sideId === null) return null;
      return <div key={id} {...pane(id, "inspector-body in-body aside-body")}>
        {historyOnly ? resumeStatus ?? <p className="hint">{tr("web.history_unavailable")}</p>
          : <SidePanel sideId={sideId} active={open && shows(id)}
            takesFocus={active === id && (tabs.touched || sides.focusRequest > 0)} focusRequest={sides.focusRequest} />}
      </div>;
    })}
    {kept.includes("context") && <div {...pane("context")}>
      <ContextPanel breakdown={breakdown} usage={state.usage} historyOnly={historyOnly} model={state.session.model}
        mcpServers={state.mcp_servers} onCommand={onCommand ?? onFeedback}
        onToggleMcp={(name, enabled) => api.setMcpServer(sessionId, name, enabled)}
        onReconnectMcp={(name) => api.reconnectMcpServer(sessionId, name)}
        onTrustMcp={(name) => api.trustMcpServer(sessionId, name, true)}
        onShowCall={showCall} onShowMessage={showMessage} sessionId={sessionId}
        loadDetail={historyOnly ? undefined : loaders.loadDetail}
        loadRequest={historyOnly ? undefined : loaders.loadRequest}
        loadSkills={historyOnly ? undefined : loaders.loadSkills} onToggleSkill={loaders.onToggleSkill} />
    </div>}
    {lowerItem && <SplitBar item={lowerItem} ratio={splitRatio} onResize={setSplitRatio}
      onDrag={startSplitDrag} onFocus={() => show(lowerItem.id)} onClose={() => tabs.split(null)} />}
    </div></FileContext.Provider>
    </div>
  </aside>;
}
