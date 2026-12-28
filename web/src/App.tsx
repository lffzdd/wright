import { Brain, Clock, MagnifyingGlass, PuzzlePiece, Warning, X } from "@phosphor-icons/react";
import { useState, type CSSProperties } from "react";
import { CodeWrapContext } from "./components/code/codeWrap";
import { useT } from "./i18n";
import { onPhone } from "./transport";
import { composerConnection, useTabTitle } from "./app/browser";
import { useConsoleNotifications } from "./app/useConsoleNotifications";
import { consoleSettings, useDocumentStyle } from "./app/consoleSettings";
import {
  Inspector, MemoryPage, type MemoryTab, SchedulesPage, SearchDialog, SettingsPage, SkillsPage, usePartsAhead,
} from "./app/parts";
import { useAppearance } from "./app/useAppearance";
import { useDefaultModel } from "./app/useDefaultModel";
import { useConsoleBoot } from "./app/useConsoleBoot";
import { useConsolePreferences } from "./app/useConsolePreferences";
import { useCapabilityCounts } from "./app/useCapabilityCounts";
import { LOCAL_DRAFT, useDrafts } from "./app/useDrafts";
import { useFocusRequests, useInspectorLinks } from "./app/useFocusRequests";
import { useGitStatus } from "./app/useGitStatus";
import { useGlobalShortcuts } from "./app/useGlobalShortcuts";
import { resolvedShortcut } from "./app/shortcuts";
import { useOpenInEditor } from "./app/useOpenInEditor";
import { hasReviewableChanges, useReviewLayout } from "./app/useReviewLayout";
import { useServerLatency } from "./app/useServerLatency";
import { useSessionActions } from "./app/useSessionActions";
import { useSessionList } from "./app/useSessionList";
import { useSessionStream } from "./app/useSessionStream";
import { useSettingsDialog } from "./app/useSettingsDialog";
import { useToast } from "./app/useToast";
import { useTurnCancel } from "./app/useTurnCancel";
import { focusComposer, useWorkspaceLayout } from "./app/useWorkspaceLayout";
import { useWorkspaces } from "./app/useWorkspaces";
import { hasDraftContent, withFileReference, withRequest } from "./components/composer/draft";
import type { Ask } from "./components/inspector/branch/BranchBar";
import { effortOf } from "./components/composer/effort";
import { ComposerBars } from "./components/composer/ComposerBars";
import { Composer } from "./components/composer/Composer";
import { CapabilityTopbar } from "./components/panels/CapabilityTopbar";
import { InspectorResizeHandle } from "./components/inspector/InspectorResizeHandle";
import { SidebarResizeHandle } from "./components/session/SidebarResizeHandle";
import type { SectionId } from "./components/panels/settings/entries";
import { ConversationHeader, RailToggle } from "./components/session/ConversationHeader";
import { SessionBranch } from "./components/session/SessionBranch";
import { WelcomePane } from "./components/session/WelcomePane";
import { SessionTerminal } from "./components/terminal/SessionTerminal";
import { useShellsBusy } from "./components/terminal/useShellsBusy";
import { terminalHost, useTerminalPanel } from "./app/useTerminalPanel";
import { ContextRing } from "./components/session/ContextRing";
import { ArchivedSessions } from "./components/session/ArchivedSessions";
import { SessionRail } from "./components/session/SessionRail";
import { GoneNotice } from "./components/composer/GoneNotice";
import { sessionTitle, titleOf } from "./components/session/session";
import { AddWorkspaceDialog } from "./components/session/AddWorkspaceDialog";
import { confirmDialog, DialogHost } from "./components/ui/dialogs";
import { TooltipHost } from "./components/ui/TooltipHost";
import { Icon } from "./components/ui/Icon";
import { InteractionDock, Timeline } from "./components/timeline/Timeline";
import { OpenEditorContext, OpenFileContext } from "./components/code/openFile";
import { SideChatScope } from "./components/side/SideChatScope";
import { OpenSubagentContext } from "./components/timeline/subagentIndex";

type Panel = null | "search";
/** A capability screen that replaces the conversation in the main area. */
type Page = null | "memory" | "skills" | "schedules";
/** Runs `close` when `open`; says whether it did, for the Escape chain. */
const closeIf = (open: boolean, close: () => void) => {
  if (open) close();
  return open;
};

export default function App() {
  const tr = useT();
  const phone = onPhone();
  const [project, setProject] = useState<Record<string, unknown> | null>(null);
  const [fatal, setFatal] = useState("");
  const fail = (error: unknown) => setFatal(String(error));
  const layout = useWorkspaceLayout();
  const {
    railOpen, setRailOpen, sidebarWidth, setSidebarWidth, commitSidebarWidth, inspectorOpen, inspectorView,
    narrowInspector, setNarrowInspector, compactViewport, inspectorCompact, openInspector, closeInspector,
    toggleInspector,
  } = layout;
  const appearance = useAppearance();
  const [panel, setPanel] = useState<Panel>(null);
  const [page, setPage] = useState<Page>(null);
  const [memoryTab, setMemoryTab] = useState<MemoryTab>("facts");
  const [toast, setToast] = useToast();
  const settings = useSettingsDialog(() => setToast(tr("web.phone.only_there")));
  const openSettings = (section?: SectionId, trigger?: HTMLElement) => {
    setPanel(null);
    setRailOpen(false);
    settings.open(section, trigger);
  };
  const [renaming, setRenaming] = useState<string | null>(null);
  const [addingWorkspace, setAddingWorkspace] = useState(false);
  const [submitSeq, setSubmitSeq] = useState(0);
  const markSubmitted = () => setSubmitSeq((count) => count + 1);
  const drafts = useDrafts();
  const { updateDraft } = drafts;
  const workspaces = useWorkspaces(setFatal);
  const { workspaceId, projectKey } = workspaces;
  const list = useSessionList(workspaces);
  const preferences = useConsolePreferences({
    appearance, layout,
    onDefaultExecution: drafts.setDefaultExecution, onDefaultPermission: drafts.setDefaultPermission,
  });
  const { settingsView, runtimeSaved, savePreference } = preferences;
  const booted = useConsoleBoot({ preferences, workspaces, list, drafts, setProject, setFatal });
  const { sessions, selected, browsing, refreshSessions } = list;
  usePartsAhead(booted, selected !== null);
  const ui = consoleSettings(settingsView);
  const defaultModel = useDefaultModel(project, settingsView);
  useDocumentStyle(ui);
  useConsoleNotifications(sessions, ui.notifications, ui.approvalSound);
  const serverLatency = useServerLatency(booted);
  const selectedProjectId = String(workspaceId.current || project?.project_id || "");
  const { counts: capabilityCounts, refresh: refreshCounts } = useCapabilityCounts(selectedProjectId, page !== null);
  const focus = useFocusRequests(selected);

  const { state, setState, epoch, sendCommand, submitTurn, cancelQueued, respondToInteraction } = useSessionStream({
    selected, browsing, setBrowsing: list.setBrowsing, sessions, workspaceId, refreshSessions,
    draftsRef: drafts.draftsRef, updateDraft, setFatal,
  });
  const { openFileAt, openSubagent, showInspectorTab } = useInspectorLinks(selected, focus, openInspector);
  const inspectorShown = inspectorCompact ? inspectorOpen && narrowInspector : inspectorOpen;
  const terminal = useTerminalPanel(ui.terminalDock, inspectorCompact, terminalHost(
    { open: inspectorShown && !page, tab: inspectorView.tab, close: closeInspector }, showInspectorTab));
  const shellsBusy = useShellsBusy(phone ? null : selectedProjectId || null, Boolean(state) && !terminal.open);
  const git = useGitStatus({ state, projectId: booted ? selectedProjectId || null : null, shellsBusy,
    launchBranch: workspaceId.current === workspaces.launchId.current ? project?.branch : null });
  const review = useReviewLayout(
    layout, Boolean(!page && state && selected), selected, hasReviewableChanges(git, state),
  );
  const { sidebarOpen, toggleRail, inspectorWidth, inspectorMax, setInspectorWidth, commitInspectorWidth } = review;
  const actions = useSessionActions({
    list, workspaces, state, setState, epoch, drafts, setFatal, onRewound: markSubmitted,
  });
  const cancelTurn = useTurnCancel(sendCommand);

  const openInEditor = useOpenInEditor(selected, state?.session.project_id, settingsView?.editors, setToast);
  const startDraft = () => { setPage(null); list.showDraft(); setState(null); if (!compactViewport) focusComposer(); };

  useGlobalShortcuts({
    overrides: ui.shortcuts,
    settingsOpen: () => settings.openRef.current,
    toggleSettings: () => { if (settings.openRef.current) settings.close(); else openSettings(); },
    openSearch: () => setPanel("search"),
    newSession: startDraft,
    cancelTurn: () => { cancelTurn().catch(() => undefined); },
    toggleSidebar: toggleRail,
    toggleInspector,
    toggleTerminal: () => { if (state && !page && !phone) terminal.toggle(); },
    openAside: () => { if (state && !page) showInspectorTab("aside"); },
    escapeSteps: [
      () => closeIf(panel !== null, () => setPanel(null)),
      () => closeIf(page !== null, () => setPage(null)),
      () => closeIf(inspectorCompact && narrowInspector, closeInspector),
    ],
    dismissAll: () => { setPanel(null); setRailOpen(false); setNarrowInspector(false); },
    answerApproval: (choice) => {
      const interaction = state?.pending_interactions.find((item) => item.kind === "permission");
      if (!interaction || browsing !== "live" || !interaction.choices?.some((item) => item.id === choice)) return false;
      respondToInteraction(interaction.request_id, choice);
      return true;
    },
  });

  const selectSession = (session: Parameters<typeof actions.selectSession>[0]) => {
    setPage(null);
    setRenaming(null);
    setRailOpen(false);
    actions.selectSession(session);
  };
  const openSession = async (sessionId: string) => {
    const session = await actions.findSession(sessionId);
    if (session) { selectSession(session); setPanel(null); } else setFatal(tr("web.session_gone"));
  };
  const renameSession = (session: { session_id: string; user_goal?: string }, title: string) => {
    setRenaming(null);
    actions.renameSession(session, title).catch(fail);
  };
  const leaveWorkspace = () => { list.showDraft(); setState(null); focus.clearFileFocus(); };

  const execution = state?.session.execution ?? state?.session.status;
  const running = execution === "running" || execution === "waiting_for_input";
  const directoryQueued = execution === "queued";
  const cardWaits = browsing === "live" && Boolean(state?.pending_interactions.length);
  const questionWaits = browsing === "live" && Boolean(state?.pending_interactions.some((item) => item.kind !== "permission"));
  const bgWaitingCount = sessions.filter((item) => item.session_id !== selected && item.pending_interactions).length;
  const draftKey = projectKey() ? `draft:${projectKey()}` : LOCAL_DRAFT;
  const composerOwner = selected && browsing !== "draft" ? selected : draftKey;
  const draft = drafts.draftFor(composerOwner);
  const selectedWorkspace = workspaces.workspaces.find((item) => item.project_id === workspaceId.current);
  const projectName = String(selectedWorkspace?.name ?? project?.name ?? tr("web.local"));
  const launchProject = String(project?.project_id ?? "");
  // The same list Settings assigns roles from, so the two never disagree.
  const models = settingsView?.models?.role_choices
    ?? (Array.isArray(project?.models) ? project.models as string[] : []);
  // Sessions waiting on the person, counted in the tab title so a background tab still asks.
  useTabTitle(sessions, state);

  if (fatal && !project) return <main className="fatal"><Warning size={28} /><h1>{tr(fatal === tr("web.signed_out") ? "web.signed_out_title" : "web.fatal_title")}</h1><p>{fatal}</p><button className="button primary" onClick={() => location.reload()}>{tr("web.reload")}</button></main>;
  const breakdown = state?.context_breakdown;
  // The session list refreshes on its own, so a title named after the first turn shows up here too.
  const listed = state ? sessions.find((item) => item.session_id === state.session.session_id) : undefined;
  const headerTitle = state ? sessionTitle(listed?.user_goal ? { ...state.session, user_goal: listed.user_goal } : state.session, tr) : "";
  const railExpanded = compactViewport ? railOpen : sidebarOpen;
  const railToggle = <RailToggle expanded={railExpanded} compact={compactViewport} waitingCount={bgWaitingCount}
    shortcut={resolvedShortcut("sidebar", ui.shortcuts)} onToggle={toggleRail} />;
  const liveMcp = browsing === "live" && state?.mcp_servers && state.session.project_id === selectedProjectId
    ? { id: state.session.session_id, servers: state.mcp_servers } : undefined;
  const branchChip = <SessionBranch session={state?.session} repo={project?.git} git={git} move={actions.move} />;
  const inspectorToggle = selected
    ? { shown: inspectorShown, toggle: toggleInspector, shortcut: resolvedShortcut("inspector", ui.shortcuts) } : undefined;
  const navRow = (target: Exclude<Page, null>, NavIcon: typeof Brain) => {
    const count = capabilityCounts[target];
    return <button type="button" className={`nav-row${page === target ? " selected" : ""}`} aria-current={page === target ? "page" : undefined} onClick={() => { setPage(target); setRailOpen(false); }}><NavIcon size={14} />{tr(`web.${target}`)}{count !== null && count > 0 && <span className="nav-count">{count}</span>}</button>;
  };
  /** Puts text into the composer and focuses it; on narrow screens the inspector would cover it. */
  const toComposer = (patch: Parameters<typeof updateDraft>[1]) => {
    if (!selected) return;
    updateDraft(selected, patch);
    if (inspectorCompact) closeInspector();
    focusComposer();
  };
  const appendPrompt: Ask = (text, document) => toComposer((current) => withRequest(current, text, document));
  const setDraftCommand = (command: string) => toComposer((current) => ({ ...current, command }));
  const showMessage = (target: Parameters<typeof focus.revealCall>[1]) => {
    if (!selected) return;
    focus.revealCall(selected, target);
    // On narrow screens the inspector covers the conversation.
    if (inspectorCompact) closeInspector();
  };
  const terminalNode = selected && state && terminal.placement === "bottom" && terminal.open ? <SessionTerminal panel={terminal} state={state}
    projectId={selectedProjectId || null} onShow={(callId) => showMessage({ callId })} onAsk={appendPrompt}
    onCommandEnd={git.refresh} /> : null;
  const emptyPane = selected ? <p className="hint" role="status">{tr("web.loading_session")}</p> : <WelcomePane
    draftKey={draftKey} draft={draft} updateDraft={updateDraft} projectName={projectName} view={settingsView}
    railToggle={railToggle} branchChip={branchChip} git={Boolean(project?.git)} effort={drafts.draftPolicy.effort}
    workLabel={selectedWorkspace?.root ?? (typeof project?.project_root === "string" ? project.project_root : "")}
    composer={{
      sendWithModifier: ui.sendWithModifier, projectId: projectKey() || null, models,
      currentModel: drafts.draftPolicy.model || defaultModel, modelOverview: settingsView?.models,
      onManageModels: () => openSettings("models"), onModel: (model) => drafts.chooseDraftPolicy({ model }),
      onEffort: (effort) => drafts.chooseDraftPolicy({ effort }),
      interactionMode: drafts.draftPolicy.interaction_mode, permissionMode: drafts.draftPolicy.permission_mode,
      onPolicy: async (body) => drafts.chooseDraftPolicy(body),
      submit: (commandId, prompt, attachmentIds, documentIds, references, quotes) =>
        actions.beginTurn(draftKey, commandId, prompt, attachmentIds, documentIds, references, quotes),
    }} />;
  return <div className="app-viewport" data-code-wrap={ui.codeWrap || undefined}
    style={{ "--message-font-size": `${ui.messageSize}px` } as CSSProperties}><CodeWrapContext value={ui.codeWrap}>
    <SideChatScope mainId={selected} live={browsing === "live" && Boolean(state)} drafts={drafts} toMain={toComposer}
      showSide={(id) => showInspectorTab(`aside:${id}`)} showMain={() => { if (inspectorCompact) closeInspector(); }}
      onFilesChanged={git.refreshNow} onError={fail} onMissing={() => setToast(tr("web.quote.missing"))}
      settings={{
        projectId: selectedProjectId || null, models, modelOverview: settingsView?.models,
        sendWithModifier: ui.sendWithModifier, onManageModels: () => openSettings("models"),
        onViewChanges: () => showInspectorTab("changes"),
      }}>
    <div className="workspace-grid" inert={settings.shown}
      data-inspector={!page && state && selected && inspectorOpen ? "open" : "closed"}
      data-sidebar={sidebarOpen ? "open" : "closed"}
      style={{ "--inspector-width": `${inspectorWidth}px`, "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}>
      <SessionRail
        projectName={projectName} projectRoot={String(selectedWorkspace?.root ?? project?.project_root ?? "")}
        search={<button type="button" className="search-trigger sb-search" onClick={() => setPanel("search")}><MagnifyingGlass size={14} className="ic" /><span>{tr("web.search_bar")}</span><kbd className="kbd">{resolvedShortcut("palette", ui.shortcuts)}</kbd></button>}
        newSessionShortcut={resolvedShortcut("newSession", ui.shortcuts)}
        footer={<><button type="button" className="icon-button" data-tip={tr("web.theme")} aria-label={tr("web.theme")} onClick={() => savePreference({ theme: appearance.theme === "dark" ? "light" : "dark" }).catch(fail)}>{appearance.theme === "dark" ? <Icon name="sun" /> : <Icon name="moon" />}</button>
          <button type="button" className="icon-button settings-trigger" aria-haspopup="dialog" aria-expanded={settings.shown} aria-label={tr("web.settings")} data-tip={`${tr("web.settings")} (${resolvedShortcut("settings", ui.shortcuts)})`} onClick={(event) => openSettings(undefined, event.currentTarget)}><Icon name="sliders" /></button>
        </>}
        sessions={sessions} selected={page ? null : selected} onSelect={selectSession}
        onCreate={() => { startDraft(); list.remember(null); }}
        open={railOpen} collapsed={!sidebarOpen && !compactViewport}
        connectionLatency={state?.connection === "reconnecting" ? null : serverLatency}
        workspaces={workspaces.workspaces}
        onSelectWorkspace={(projectId) => {
          workspaces.selectWorkspace(projectId); leaveWorkspace(); setRailOpen(false);
        }}
        onRegisterWorkspace={phone ? undefined : () => setAddingWorkspace(true)}
        onUnregisterWorkspace={phone ? undefined : (target) => {
          confirmDialog({ title: tr("web.unregister_confirm", { name: target.name }), message: tr("web.unregister_help"), confirmLabel: tr("web.unregister_workspace"), danger: true }).then(async (ok) => {
            if (!ok) return;
            await workspaces.unregisterWorkspace(target.project_id);
            leaveWorkspace(); await refreshSessions();
          }).catch(fail);
        }}
        renaming={renaming} onRenameStart={(session) => setRenaming(session.session_id)}
        onRenameCancel={() => setRenaming(null)} onRenameSubmit={renameSession}
        onCopyId={() => setToast(tr("web.copied_session_id"))}
        onArchive={(session) => actions.archiveSession(session.session_id).catch(fail)}
        onDelete={(session) => { actions.deleteSession(session).catch(fail); }}
        archived={<ArchivedSessions
          projectId={selectedProjectId || undefined} changed={sessions} actions={actions} onError={fail} />}
        onClose={(session) => actions.closeSession(session).catch(fail)}
        nav={<>{!phone && <>{navRow("memory", Brain)}{navRow("skills", PuzzlePiece)}</>}{navRow("schedules", Clock)}</>}
      >{!workspaces.workspaces.length && <p className="empty-small">{tr("web.launch_project")}</p>}</SessionRail>
      {sidebarOpen && !compactViewport && <SidebarResizeHandle
        width={sidebarWidth} onWidthChange={setSidebarWidth} onCommit={commitSidebarWidth} />}
      {page ? <main className="conversation capability-main">
        <CapabilityTopbar railToggle={railToggle} sessionTitle={state ? headerTitle : undefined}
          onBack={() => setPage(null)} />
        {page === "memory" && <MemoryPage projectId={selectedProjectId || null} onChanged={refreshCounts}
          tab={memoryTab} onTab={setMemoryTab} />}
        {page === "skills" && <SkillsPage projectId={selectedProjectId || null} onChanged={refreshCounts} />}
        {page === "schedules" && <SchedulesPage projectId={selectedProjectId || null} openSession={openSession} onChanged={refreshCounts} />}
      </main> : <main className="conversation">
        {state ? <>
          <ConversationHeader state={state} title={headerTitle} projectName={projectName} railToggle={railToggle}
            branchChip={branchChip} onBeginRename={() => setRenaming(null)}
            onRename={(title) => renameSession(state.session, title)} inspector={inspectorToggle} />
          <OpenFileContext.Provider value={openFileAt}><OpenSubagentContext.Provider value={openSubagent}>
          <Timeline
            key={state.session.session_id}
            state={state}
            quoteScope="main" restoreScroll={ui.restoreSession} queuedBehind={titleOf(sessions, state.session.queue_name, tr)}
            followSeq={submitSeq}
            revealCall={focus.callFocus?.sessionId === state.session.session_id ? focus.callFocus : null}
            messageActions={actions.messageActions && { ...actions.messageActions, modelSettings: () => openSettings("models") }}
            onViewChanges={() => showInspectorTab("changes")}
            onSuggest={(text) => toComposer((current) => ({ ...current, prompt: text }))} onAsk={appendPrompt}
          >
          {(jump) => <>
          {/* The way back stands above a waiting card, which it would cover. */}
          {cardWaits && <>{jump}
            <InteractionDock
              sessionId={state.session.session_id} root={state.session.execution_root}
              pending={state.pending_interactions} sendWithModifier={ui.sendWithModifier}
              respond={(requestId, answer) => respondToInteraction(requestId, answer)}
            /></>}
          <div className="composer-wrap">
            <div className="composer-inner">
            {!cardWaits && jump}
            <ComposerBars state={state} live={browsing === "live"} busy={Boolean(running || directoryQueued)}
              hideWaitingStatus={cardWaits}
              onOpenSubagents={() => showInspectorTab("task")}
              onStop={hasDraftContent(draft) ? () => { cancelTurn().catch(() => undefined); } : undefined}
              onCancelQueued={cancelQueued} onStartPlan={actions.startPlan}
              onGoal={actions.changeGoal} onError={fail} />
            {browsing === "preview" && state.session.recoverable === false ? <GoneNotice onNewSession={startDraft} /> : <Composer
              key={state.session.session_id}
              sendWithModifier={ui.sendWithModifier}
              sessionId={state.session.session_id}
              context={typeof breakdown?.total === "number" && <ContextRing total={breakdown.calibrated_used ?? breakdown.used ?? breakdown.total} limit={breakdown.limit} onClick={() => showInspectorTab("context")} />}
              projectId={projectKey() || null} mcpServers={state.mcp_servers}
              deferUploads={browsing === "preview"}
              connection={composerConnection(state, browsing === "preview")}
              draft={draft} updateDraft={updateDraft}
              running={Boolean(running || directoryQueued)} waitingQuestion={questionWaits} models={models}
              currentModel={state.session.model ?? ""}
              modelOverview={settingsView?.models}
              onManageModels={() => openSettings("models")}
              onModel={(model) => actions.changeModel(model).catch(fail)}
              effort={effortOf(state.session)} onEffort={(effort) => { actions.changeEffort(effort).catch(fail); }}
              interactionMode={state.session.interaction_mode ?? "agent"}
              permissionMode={state.session.permission_mode ?? "default"}
              executionMode={state.session.execution_mode ?? "sandbox"}
              onPolicy={actions.updatePolicy}
              onPermissionPanel={() => showInspectorTab("permissions")}
              submit={(commandId, prompt, attachmentIds, documentIds, references, quotes) => {
                markSubmitted();
                if (browsing === "live") return submitTurn(commandId, prompt, attachmentIds, documentIds, references, quotes);
                return actions.beginTurn(
                  composerOwner, commandId, prompt, attachmentIds, documentIds ?? [], references ?? [], quotes ?? [],
                );
              }}
              cancel={async () => { await cancelTurn(); }}
              cancelAll={state.queued_commands?.length > (state.active_turn ? 0 : 1)
                ? async () => { await sendCommand({ type: "turn.cancel_all", command_id: crypto.randomUUID() }); }
                : undefined}
            />}
            </div>
          </div>
          </>}
          </Timeline>
          </OpenSubagentContext.Provider></OpenFileContext.Provider>
          {terminalNode}
        </> : emptyPane}
      </main>}
      {!page && state && selected && inspectorOpen && !inspectorCompact && <InspectorResizeHandle
        width={inspectorWidth} max={inspectorMax}
        onWidthChange={setInspectorWidth} onCommit={commitInspectorWidth} />}
      {!page && state && selected ? <OpenEditorContext value={openInEditor}><OpenFileContext.Provider value={openFileAt}><Inspector key={selected} state={state} onPermissionSettings={() => openSettings("permissions")}
        respondToApproval={browsing === "live" ? respondToInteraction : undefined} sessionId={selected}
        open={inspectorShown} narrow={inspectorCompact && narrowInspector} close={closeInspector} view={inspectorView}
        focusPath={focus.fileFocus?.path} focusLine={focus.fileFocus?.line} focusRequest={focus.fileFocus?.request}
        uncommitted={git.uncommitted} onFilesChanged={git.refreshNow} tabRequest={focus.tabRequest}
        subagentRequest={focus.subagentFocus} showCall={(callId) => showMessage({ callId })}
        showMessage={showMessage} onTerminal={phone ? undefined : terminal.show} shortcuts={ui.shortcuts}
        keepTerminalTabs={inspectorCompact && terminal.chosen === "inspector"}
        terminal={terminal.placement === "inspector" && !phone ? { projectId: selectedProjectId || null, onCommandEnd: git.refresh, onMoveOut: terminal.switchDock } : null}
        onResume={actions.resumeSelected} onFeedback={appendPrompt} onCommand={setDraftCommand}
        onReference={(path, lines) => toComposer((now) => withFileReference(now, path, selectedProjectId, lines))}
      /></OpenFileContext.Provider></OpenEditorContext> : null}
    </div>
    </SideChatScope>
    {railOpen && <button className="sidebar-backdrop" aria-label={tr("web.close_sessions")} onClick={() => setRailOpen(false)} />}
    {state && selected && inspectorOpen && narrowInspector && inspectorCompact && <button className="inspector-backdrop" aria-label={tr("web.close_inspector")} onClick={closeInspector} tabIndex={-1} />}
    {fatal && project && <div className="toast" role="alert"><Warning size={16} /><span>{fatal}</span><button className="icon-button" onClick={() => setFatal("")} aria-label={tr("web.dismiss")}><X size={14} /></button></div>}
    {toast && !fatal && <div className="toast" role="status"><span>{toast}</span></div>}
    {panel === "search" && <SearchDialog sessionId={selected} projectId={state?.session.project_id || workspaceId.current || launchProject || null} previewFiles={!selected} close={() => setPanel(null)}
      openFile={(path) => { setPanel(null); openFileAt(path); }} openSession={openSession} openSettings={openSettings}
      sessions={sessions} newSession={() => { setPanel(null); startDraft(); list.remember(null); }} />}
    {settings.mounted && <SettingsPage key={settings.generation} theme={appearance.themeChoice} shown={settings.shown}
      onRuntimeSaved={runtimeSaved} onPermissionDefault={drafts.setDefaultPermission} liveMcp={liveMcp}
      onConfigurationApplied={() => preferences.refreshConfiguration(selectedProjectId || null)} save={savePreference}
      thoughtStyle={appearance.thoughtStyle} turnSteps={appearance.turnSteps} inspectorOpen={inspectorOpen}
      onSection={settings.setSection} projectId={selectedProjectId || null} section={settings.section}
      onOpenMemory={(kind) => { settings.close(); setMemoryTab(kind); setPage("memory"); setRailOpen(false); }}
      onOpenSkills={() => { settings.close(); setPage("skills"); setRailOpen(false); }} onClose={settings.close} />}
    {addingWorkspace && <AddWorkspaceDialog close={() => setAddingWorkspace(false)}
      register={async (path, url) => { await workspaces.registerWorkspace(path, url); await refreshSessions(); }} />}
    <DialogHost /><TooltipHost />
  </CodeWrapContext></div>;
}
