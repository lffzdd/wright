import {
  useCallback, useEffect, useEffectEvent, useRef, useState,
  type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode,
} from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { ContextDetailQuery, GitChange, Grants, MessageTarget, ViewState } from "../../types";
import { FileContext } from "../code/openFile";
import { useSessionFiles } from "../code/useFileResolver";
import { InspectorPermissionActivity } from "../permissions/InspectorPermissionActivity";
import { PermissionsPanel } from "../permissions/permissions";
import { Icon } from "../ui/Icon";
import { InspectorTabs, TAB_ICONS, type InspectorTab } from "./InspectorTabs";
import { ChangesPanel } from "./ChangesPanel";
import { ContextPanel } from "./ContextPanel";
import { FilesPanel, isWorkUse } from "./FilesPanel";
import { OverviewPanel } from "./OverviewPanel";
import type { OverviewRow } from "./TaskOverview";
import { mergeAccessed, normalizeRoot, projectRelative } from "./filesModel";
import { useWorkspaceFiles } from "./useWorkspaceFiles";

export type { InspectorTab };
export { shortTime } from "./TaskOverview";
export { projectRelative };
type FileMeta = { size?: number; additions?: number; deletions?: number };
/** Files and Changes can share the panel: the selected one on top, the other below. */
const SPLIT_PARTNER: Partial<Record<InspectorTab, InspectorTab>> = { files: "changes", changes: "files" };
const SPLIT_MIN = 0.2;
const clampSplit = (value: number) => Math.min(1 - SPLIT_MIN, Math.max(SPLIT_MIN, value));
const SPLIT_STEP: Record<string, number> = { ArrowUp: -0.05, ArrowDown: 0.05 };
const SPLIT_DEFAULT = 0.55;
const FOCUSABLE = [
  'button:not([disabled]):not([tabindex="-1"])', "a[href]", "input:not([disabled])", "select:not([disabled])",
  "textarea:not([disabled])", '[tabindex="0"]',
].join(", ");

/** The bar between split panes: drag or arrow keys resize, the title focuses the lower pane. */
function SplitBar({ tab, count, ratio, onResize, onDrag, onFocus, onClose }: {
  tab: InspectorTab;
  count: number;
  ratio: number;
  onResize: (ratio: number | ((current: number) => number)) => void;
  onDrag: (event: ReactPointerEvent<HTMLElement>) => void;
  onFocus: () => void;
  onClose: () => void;
}) {
  const tr = useT();
  const name = tr(`web.tab.${tab}`);
  return <div className="inspector-split-bar" style={{ order: 2 }}>
    <div className="inspector-split-grip" role="separator" aria-orientation="horizontal" aria-label={tr("web.split_resize")}
      tabIndex={0} aria-valuemin={SPLIT_MIN * 100} aria-valuemax={(1 - SPLIT_MIN) * 100}
      aria-valuenow={Math.round(ratio * 100)} onPointerDown={onDrag} onDoubleClick={() => onResize(SPLIT_DEFAULT)}
      onKeyDown={(event) => {
        const step = SPLIT_STEP[event.key];
        if (step === undefined) return;
        event.preventDefault(); onResize((value) => clampSplit(value + step));
      }} />
    <button type="button" className="inspector-split-title" onClick={onFocus} title={tr("web.split_focus", { name })}>
      <Icon name={TAB_ICONS[tab]} size={13} /><span>{name}</span>{count > 0 && <small className="cnt">{count}</small>}
    </button>
    <button type="button" className="icon-button inspector-split-close" onClick={onClose}
      aria-label={tr("web.split_close", { name })} title={tr("web.split_close", { name })}><Icon name="x" size={13} /></button>
  </div>;
}

export function Inspector({
  onPermissionSettings, respondToApproval, state, sessionId, open, narrow = false, focusPath = null, focusLine,
  focusRequest = 0, tabRequest, subagentRequest, close, onResume, onFeedback, onReference, showCall, showMessage,
  terminal, terminalToggle, uncommitted = null, onFilesChanged,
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
  tabRequest?: { tab: InspectorTab; request: number };
  /** A subagent to show in the Overview tab; a new `request` repeats it. */
  subagentRequest?: { taskId: string; request: number } | null;
  close: () => void;
  onResume?: () => Promise<unknown>;
  onFeedback?: (feedback: string) => void;
  onReference?: (path: string) => void;
  showCall?: (callId: string) => void;
  showMessage?: (target: MessageTarget) => void;
  /** The terminal, when it is docked in the inspector's lower part. */
  terminal?: ReactNode;
  terminalToggle?: ReactNode;
  /** Uncommitted files in the session's directory, the header's own number; null when unknown. */
  uncommitted?: number | null;
  /** The Changes panel found or made changes the count does not have yet. */
  onFilesChanged?: () => void;
}) {
  const tr = useT();
  // Stable per session, so the Context detail pane fetches once per selection.
  const loadContextDetail = useCallback(
    (query: ContextDetailQuery) => api.contextDetail(sessionId, query), [sessionId]);
  const loadContextRequest = useCallback((raw?: boolean) => api.contextRequest(sessionId, raw), [sessionId]);
  const loadSkills = useCallback(() => api.skills(sessionId).then((result) => result.skills), [sessionId]);
  const toggleSkill = useCallback((id: string, enabled: boolean) =>
    api.setSkill(sessionId, id, enabled).then((result) => result.skills), [sessionId]);
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open || !narrow) return;
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')?.focus();
    return () => {
      if (previous?.isConnected) previous.focus();
      else document.querySelector<HTMLButtonElement>('button[aria-controls="workspace-inspector"]')?.focus();
    };
  }, [open, narrow]);
  const [tab, setTab] = useState<InspectorTab>("task");
  // Files and Changes stay mounted once opened, so their trees, previews and scroll survive tab switches.
  // Other parts of the window (the header's context meter) can ask for a tab.
  const requestedTab = tabRequest?.tab;
  const tabRequestId = tabRequest?.request;
  const [subagentId, setSubagentId] = useState<string | null>(null);
  useEffect(() => {
    if (!requestedTab) return;
    setTab(requestedTab);
    if (requestedTab === "task") setSubagentId(null);
  }, [requestedTab, tabRequestId]);
  useEffect(() => {
    if (!subagentRequest) return;
    setSubagentId(subagentRequest.taskId);
    setTab("task");
  }, [subagentRequest]);
  // Choosing Overview while a subagent's details fill it goes back to the overview.
  const chooseTab = (next: InspectorTab) => {
    if (next === "task" && tab === "task") setSubagentId(null);
    setTab(next);
  };
  const [filesVisited, setFilesVisited] = useState(false);
  const [changesVisited, setChangesVisited] = useState(false);
  // The split is opt-in and only pairs Files with Changes; the lower pane has its own header and close button.
  const [split, setSplit] = useState(false);
  const [splitRatio, setSplitRatio] = useState(SPLIT_DEFAULT);
  const panesRef = useRef<HTMLDivElement>(null);
  const splitWith = SPLIT_PARTNER[tab];
  const splitTab = split ? splitWith ?? null : null;
  const shows = (item: InspectorTab) => tab === item || splitTab === item;
  const showsFiles = shows("files");
  const showsChanges = shows("changes");
  useEffect(() => {
    if (showsFiles) setFilesVisited(true);
    if (showsChanges) setChangesVisited(true);
  }, [showsFiles, showsChanges]);
  const startSplitDrag = (event: ReactPointerEvent<HTMLElement>) => {
    const panes = panesRef.current;
    if (!panes || event.button !== 0) return;
    event.preventDefault();
    const rect = panes.getBoundingClientRect();
    const move = (moveEvent: PointerEvent) => {
      if (rect.height > 0) setSplitRatio(clampSplit((moveEvent.clientY - rect.top) / rect.height));
    };
    const stop = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", stop); document.body.classList.remove("inspector-split-resizing"); };
    document.body.classList.add("inspector-split-resizing");
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  };
  const [changes, setChanges] = useState<GitChange[] | null>(null);
  const changeCount = uncommitted ?? 0;
  const [changesFocus, setChangesFocus] = useState<{ path: string; request: number } | null>(null);
  const [recentFileMeta, setRecentFileMeta] = useState<Record<string, FileMeta>>({});
  const [filePath, setFilePath] = useState("");
  useEffect(() => {
    if (!filePath || tab !== "files") return;
    const body = panelRef.current?.querySelector<HTMLElement>("#inspector-panel-files");
    if (body) body.scrollTop = 0;
  }, [filePath, tab, focusRequest]);
  const [permissionsError, setPermissionsError] = useState("");
  const historyOnly = !state.session.active;
  const [resumeError, setResumeError] = useState("");
  const [resumeAttempt, setResumeAttempt] = useState(0);
  const needsRuntime = historyOnly && (tab === "changes" || tab === "permissions") && state.session.recoverable !== false;
  // The parent rebuilds `onResume` on every render; only a new need or a retry resumes again.
  const resumeRuntime = useEffectEvent(() => {
    if (!onResume) return;
    setResumeError("");
    onResume().catch((error) => setResumeError(error instanceof Error ? error.message : String(error)));
  });
  useEffect(() => { if (needsRuntime) resumeRuntime(); }, [needsRuntime, resumeAttempt]);
  const retryButton = <button type="button" className="text-button"
    onClick={() => setResumeAttempt((value) => value + 1)}>{tr("web.retry")}</button>;
  const resumeMessage = resumeError
    ? <><p className="form-error" role="alert">{resumeError}</p>{retryButton}</>
    : <p className="hint" role="status">{tr("web.resuming_session")}</p>;
  const resumeStatus = onResume && state.session.recoverable !== false ? resumeMessage : null;
  const { historyProjectId, canReadFiles, readTree, readFile, searchFiles, readChanges } =
    useWorkspaceFiles(sessionId, historyOnly, {
      root: state.session.execution_root, ownerId: state.session.project_id, recoverable: state.session.recoverable,
    });
  const files = useSessionFiles(state);
  const [grants, setGrants] = useState<Grants | null>(null);
  const execution = state.session.execution ?? state.session.status;
  const livePlan = state.session.active && state.connection === "connected"
    && ["running", "waiting_for_input"].includes(execution);
  const changesGeneration = useRef(0);
  useEffect(() => {
    ++changesGeneration.current;
    setChanges(null); setPermissionsError("");
    setRecentFileMeta({}); setFilePath(""); setChangesFocus(null);
    setGrants(null);
  }, [sessionId, historyOnly]);
  const refresh = useCallback(() => {
    // A history session has no runtime; its project's git status still marks the tree.
    if (historyOnly && !historyProjectId) return;
    const request = ++changesGeneration.current;
    readChanges().then((result) => {
      if (changesGeneration.current !== request) return;
      setChanges(result.changes);
    }).catch(() => { if (changesGeneration.current === request) setChanges(null); });
  }, [historyOnly, historyProjectId, readChanges]);
  // The listing only marks files in the tree, so it is read while the tree is on screen; the Changes tab lists its own.
  useEffect(() => {
    if (tab === "changes") ++changesGeneration.current;
    else if (tab === "files") refresh();
  }, [refresh, tab, execution, state.connection, uncommitted]);
  useEffect(() => {
    let current = true;
    if (tab === "permissions" && !historyOnly) {
      setPermissionsError("");
      api.grants(sessionId).then((result) => {
        if (current) { setGrants(result); setPermissionsError(""); }
      }).catch((error) => { if (current) setPermissionsError(String(error)); });
    }
    return () => { current = false; };
  }, [
    tab, sessionId, historyOnly, state.session.permission_mode, state.session.interaction_mode,
    state.permissions_revision, state.connection, state.pending_interactions,
  ]);
  // Only files inside the project can be listed or diffed; asking about
  // /etc or another checkout just produces failed requests.
  const recentlyAccessed = useEffectEvent(() => (state.accessed_files ?? [])
    .filter((item) => item.access !== "list").slice(-8)
    .map((item) => ({ ...item, path: projectRelative(item.path, state.session.execution_root) }))
    .filter((item): item is typeof item & { path: string } => item.path !== null));
  // The snapshot rebuilds the list on every update; only a change in its content refetches sizes.
  const accessedKey = JSON.stringify(state.accessed_files ?? []);
  const executionRoot = state.session.execution_root;
  useEffect(() => {
    let current = true;
    if (historyOnly) return;
    const accessed = recentlyAccessed();
    const folders = [...new Set(accessed.map((item) => {
      const path = item.path;
      return path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
    }))];
    const sizeRequest = Promise.all(folders.map((folder) => api.tree(sessionId, folder).catch(() => null)));
    void sizeRequest.then((treeResults) => {
      if (!current) return;
      const metadata: Record<string, FileMeta> = {};
      for (const row of changes ?? []) {
        metadata[row.path] = { size: row.size, additions: row.additions, deletions: row.deletions };
      }
      for (const tree of treeResults) for (const entry of tree?.entries ?? []) {
        if (entry.kind !== "file" || typeof entry.size !== "number") continue;
        metadata[entry.path] = { ...metadata[entry.path], size: entry.size };
      }
      setRecentFileMeta(metadata);
    });
    return () => { current = false; };
  }, [sessionId, historyOnly, executionRoot, accessedKey, changes]);
  // Opens a file asked for elsewhere; a later change of root alone does not switch tabs.
  const openFocusedFile = useEffectEvent((path: string) => {
    setTab("files");
    setFilePath(projectRelative(path, state.session.execution_root) ?? path);
  });
  useEffect(() => { if (focusPath) openFocusedFile(focusPath); }, [focusPath, sessionId, focusRequest]);
  const breakdown = state.context_breakdown;
  const { files: accessedFiles, counts: accessCounts } = mergeAccessed(state.accessed_files ?? [], executionRoot);
  const projectName = normalizeRoot(executionRoot ?? "").split("/").pop() ?? "";
  const workFiles = accessedFiles.filter(isWorkUse).length;
  const tabCount = (item: InspectorTab) => {
    if (item === "files") return workFiles;
    return item === "changes" ? changeCount : 0;
  };
  const fileMeta = (path: string) => recentFileMeta[projectRelative(path, state.session.execution_root) ?? path] ?? {};
  const contextLimit = breakdown?.limit ?? state.usage.context_limit ?? null;
  // The same figure as the Context tab: anchored on the provider's count when there is one.
  // The reply reserve is room kept free, not context in use.
  const contextTotal = breakdown?.calibrated_used ?? breakdown?.used ?? breakdown?.total
    ?? state.usage.context_tokens ?? null;
  const contextShare = contextLimit && typeof contextTotal === "number"
    ? Math.min(100, Math.round((contextTotal / contextLimit) * 100))
    : null;
  const contextPercent = contextShare === 0 && contextTotal ? "<1" : contextShare;
  const permissionMode = state.session.permission_mode ?? "default";
  // A question to the person waits too, but it is not a permission.
  const pendingCount = state.pending_interactions.filter((item) => item.kind === "permission").length;
  const modeKey = `web.perm_short.${permissionMode}`;
  const modeLabel = tr(modeKey) === modeKey ? permissionMode : tr(modeKey);
  const fileCount = (count: number) => {
    if (!count) return tr("web.overview.none");
    return tr(count === 1 ? "web.files_count_one" : "web.files_count", { count });
  };
  const overviewRows: OverviewRow[] = [
    { tab: "files", label: tr("web.accessed_files"), value: fileCount(workFiles) },
    { tab: "changes", label: tr("web.overview.changes"), value: uncommitted === null ? "—" : fileCount(uncommitted) },
    { tab: "context", label: tr("web.tab.context"),
      value: contextShare === null ? "—" : tr("web.overview.context_used", { percent: contextPercent ?? "" }) },
    { tab: "permissions", label: tr("web.tab.permissions"), alert: pendingCount > 0,
      value: pendingCount ? tr("web.overview.waiting", { count: pendingCount })
        : `${modeLabel} · ${tr(state.session.execution_mode === "host" ? "web.overview.host" : "web.overview.sandbox")}` },
  ];
  const tabPanel = (item: InspectorTab) => ({
    className: "inspector-body in-body", role: "tabpanel", id: `inspector-panel-${item}`,
    "aria-labelledby": `inspector-tab-${item}`,
  });
  // In a split the selected pane sits on top and the other below the bar.
  const paneProps = (item: "files" | "changes") => {
    const secondary = splitTab === item;
    const base = tabPanel(item);
    return {
      ...base,
      className: `${base.className}${secondary ? " inspector-pane-secondary" : ""}`,
      hidden: !shows(item),
      style: splitTab ? { order: secondary ? 3 : 1, flexGrow: secondary ? 1 - splitRatio : splitRatio } : undefined,
    };
  };
  const focusedFile = focusPath ? projectRelative(focusPath, state.session.execution_root) ?? focusPath : null;
  const openChanges = (path: string) => {
    setChangesFocus((current) => ({ path, request: (current?.request ?? 0) + 1 }));
    setTab("changes");
  };
  const executionBusy = (state.session.execution !== "idle" && state.session.execution !== undefined)
    || state.pending_interactions.length > 0;
  // As a narrow-screen dialog, Tab cycles inside the panel.
  const trapFocus = (event: ReactKeyboardEvent<HTMLElement>) => {
    if (!open || !narrow || event.key !== "Tab") return;
    const controls = Array.from(panelRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    const first = controls[0], last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  };
  return <aside id="workspace-inspector" ref={panelRef} inert={!open} aria-hidden={!open || undefined}
    role={narrow ? "dialog" : undefined} aria-modal={narrow || undefined} aria-label={tr("web.inspector")}
    className={`inspector ${open ? "" : "is-closed"} ${narrow ? "narrow-open" : ""}`} onKeyDown={trapFocus}>
    <div className="inspector-inner in-inner">
    <InspectorTabs tab={tab} onTab={chooseTab} counts={{ changes: changeCount, files: tabCount("files") }}
      onClose={close} pending={pendingCount} splitWith={splitWith} split={split}
      onSplit={() => setSplit(!split)} terminalToggle={terminalToggle} />
    {tab === "task" && <OverviewPanel state={state} live={livePlan} rows={overviewRows} subagentId={subagentId}
      onOpenSubagent={setSubagentId} onTab={setTab} onShow={showMessage} onAsk={onFeedback} />}
    {/* Kept mounted once opened, so the tree and preview survive tab switches. In a split
        both stay in place and only their order and size change, so neither remounts. */}
    {(shows("files") || shows("changes") || filesVisited || changesVisited) && <div ref={panesRef}
      className={`inspector-panes${splitTab ? " split" : ""}`} hidden={!shows("files") && !shows("changes")}>
    {(shows("files") || filesVisited) && <div {...paneProps("files")}>
      <FileContext.Provider value={files}><FilesPanel sessionKey={`${sessionId}:${historyOnly}:${historyProjectId ?? ""}`} canReadFiles={canReadFiles}
        historyOnly={historyOnly} accessedFiles={accessedFiles} fileMeta={fileMeta} readTree={readTree}
        readFile={readFile} searchFiles={searchFiles} filePath={filePath}
        focusLine={filePath === focusedFile ? focusLine : undefined}
        openFile={setFilePath} changes={changes ?? []} accessCounts={accessCounts} projectName={projectName}
        projectRoot={state.session.execution_root ?? undefined} openChanges={openChanges} showCall={showCall}
        onReference={onReference} /></FileContext.Provider>
    </div>}
    {(shows("changes") || changesVisited) && <div {...paneProps("changes")}>
      {historyOnly
        ? resumeStatus ?? <p className="hint">{tr("web.inspector_history_changes")}</p>
        : <ChangesPanel sessionId={sessionId} state={state} onWorkingChanges={setChanges}
          uncommitted={open && showsChanges ? uncommitted : null} onChanged={onFilesChanged}
          onFeedback={onFeedback} focus={changesFocus} onOpenFile={(path) => { setFilePath(path); setTab("files"); }} />}
    </div>}
    {splitTab && <SplitBar tab={splitTab} count={tabCount(splitTab)} ratio={splitRatio} onResize={setSplitRatio}
      onDrag={startSplitDrag} onFocus={() => setTab(splitTab)} onClose={() => setSplit(false)} />}
    </div>}
    {tab === "permissions" && <div {...tabPanel("permissions")}>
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
    {tab === "context" && <div {...tabPanel("context")}>
      <ContextPanel breakdown={breakdown} usage={state.usage} historyOnly={historyOnly} model={state.session.model}
        mcpServers={state.mcp_servers} onCommand={onFeedback}
        onToggleMcp={(name, enabled) => api.setMcpServer(sessionId, name, enabled)}
        onReconnectMcp={(name) => api.reconnectMcpServer(sessionId, name)}
        onTrustMcp={(name) => api.trustMcpServer(sessionId, name, true)}
        onShowCall={showCall} onShowMessage={showMessage} sessionId={sessionId}
        loadDetail={historyOnly ? undefined : loadContextDetail}
        loadRequest={historyOnly ? undefined : loadContextRequest}
        loadSkills={historyOnly ? undefined : loadSkills} onToggleSkill={toggleSkill} />
    </div>}
    {terminal}
    </div>
  </aside>;
}
