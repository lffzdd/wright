import { BookOpen, Brain, Bug, Clock, Compass, GitBranch, Lightning, MagnifyingGlass, Scroll, Warning, X } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { api, ApiError, bootstrap } from "./api";
import { browserLocale, setLocale, useT } from "./i18n";
import { paintTheme, paintedTheme, systemTheme } from "./theme";
import { paintThoughtStyle, paintedThoughtStyle, type ThoughtStyle } from "./thoughtStyle";
import type { ExecutionMode, FileReference, RuntimeSettingsView, SessionSummary } from "./types";
import { downloadText, tabTitle } from "./app/browser";
import { DEFAULT_SHORTCUTS, keyCombination } from "./app/shortcuts";
import { useConsoleNotifications } from "./app/useConsoleNotifications";
import { consoleSettings } from "./app/consoleSettings";
import { useCapabilityCounts } from "./app/useCapabilityCounts";
import { useServerLatency } from "./app/useServerLatency";
import { useSessionStream, type Browsing } from "./app/useSessionStream";
import { useSettingsDialog } from "./app/useSettingsDialog";
import { useWorkspaceLayout } from "./app/useWorkspaceLayout";
import { RunStatus } from "./components/composer/RunStatus";
import { Composer, ComposerHints, EnvironmentChoice } from "./components/composer/Composer";
import { emptyDraft, type Draft } from "./components/composer/draft";
import { Inspector, type InspectorTab } from "./components/inspector/Inspector";
import { InspectorResizeHandle } from "./components/inspector/InspectorResizeHandle";
import { ResizeHandle } from "./components/ui/ResizeHandle";
import { MemoryPage } from "./components/panels/memory/MemoryPage";
import { RulesPage } from "./components/panels/RulesPage";
import { SchedulesPage } from "./components/panels/SchedulesPage";
import { SearchDialog } from "./components/panels/SearchDialog";
import { SettingsPage } from "./components/panels/SettingsPage";
import type { PreferencePatch, SectionId } from "./components/panels/settings/entries";
import { defaultInspectorWidth, parseInspectorWidth } from "./components/inspector/inspectorWidth";
import { clampSidebarWidth, parseSidebarWidth, SIDEBAR_WIDTH_DEFAULT, SIDEBAR_WIDTH_MAX, SIDEBAR_WIDTH_MIN } from "./components/session/sidebarWidth";
import { HeaderTitle } from "./components/session/HeaderTitle";
import { ConsoleTerminal } from "./components/session/ConsoleTerminal";
import { ContextRing } from "./components/session/ContextRing";
import { SessionRail } from "./components/session/SessionRail";
import { conversationMarkdown, markdownFileName, rewindImpact, sessionTitle } from "./components/session/session";
import { AddWorkspaceDialog } from "./components/session/AddWorkspaceDialog";
import { confirmDialog, DialogHost, promptDialog } from "./components/ui/dialogs";
import { Icon } from "./components/ui/Icon";
import { CopyIcon, LogoMark, PanelIcon, ShareIcon, SidebarIcon } from "./components/ui/chromeIcons";
import { InteractionDock, QueuedCommands, Timeline, type MessageActions } from "./components/timeline/Timeline";
import { OpenFileContext } from "./components/code/openFile";


type WorkspaceRow = { project_id: string; name: string; root: string; selected?: boolean; exists?: boolean };
type Panel = null | "search";
/** A capability screen that replaces the conversation in the main area. */
type Page = null | "memory" | "rules" | "schedules";

export default function App() {
  const tr = useT();
  const [project, setProject] = useState<Record<string, unknown> | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [browsing, setBrowsing] = useState<Browsing>("draft");
  const browsingRef = useRef(browsing);
  browsingRef.current = browsing;
  const [fatal, setFatal] = useState("");
  const {
    railOpen, setRailOpen,
    sidebarOpen, setSidebarOpen, sidebarWidth, setSidebarWidth, commitSidebarWidth, toggleRail,
    inspectorOpen, setInspectorOpen, inspectorWidth, setInspectorWidth, commitInspectorWidth,
    narrowInspector, setNarrowInspector, compactViewport, visibility: inspectorVisibility,
    openInspector, closeInspector, toggleInspector,
  } = useWorkspaceLayout();
  const [settingsView, setSettingsView] = useState<RuntimeSettingsView | null>(null);
  const ui = consoleSettings(settingsView);
  const shortcutOverrides = useRef(ui.shortcuts);
  shortcutOverrides.current = ui.shortcuts;
  useEffect(() => {
    document.documentElement.dataset.accent = ui.accent;
    document.documentElement.dataset.mono = ui.monoFont;
    document.documentElement.toggleAttribute("data-calm", ui.reducedMotion);
  }, [ui.accent, ui.monoFont, ui.reducedMotion]);
  const [terminalOpen, setTerminalOpen] = useState(false);
  useConsoleNotifications(sessions, ui.notifications, ui.approvalSound);
  const [themeChoice, setThemeChoice] = useState<"system" | "dark" | "light">("system");
  const [theme, setTheme] = useState<"dark" | "light">(paintedTheme);
  const [thoughtStyle, setThoughtStyle] = useState<ThoughtStyle>(paintedThoughtStyle);
  const [workspaces, setWorkspaces] = useState<WorkspaceRow[]>([]);
  const [panel, setPanel] = useState<Panel>(null);
  const panelRef = useRef(panel);
  panelRef.current = panel;
  const [page, setPage] = useState<Page>(null);
  const settings = useSettingsDialog();
  const openSettings = (section?: SectionId, trigger?: HTMLElement) => {
    settings.open(section, trigger);
    setPanel(null);
    setRailOpen(false);
  };
  const pageRef = useRef(page);
  pageRef.current = page;
  const [renaming, setRenaming] = useState<string | null>(null);
  const beginHeaderRename = useRef<(() => void) | null>(null);
  const [addingWorkspace, setAddingWorkspace] = useState(false);
  const [callFocus, setCallFocus] = useState<{
    sessionId: string; callId?: string; contextId?: string; tocId?: string; request: number;
  } | null>(null);
  const [inspectorTab, setInspectorTab] = useState<{ tab: InspectorTab; request: number } | undefined>(undefined);
  const [fileFocus, setFileFocus] = useState<{
    sessionId: string; path: string; line?: number; request: number;
  } | null>(null);
  const [booted, setBooted] = useState(false);
  const cancelId = useRef<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [draftPolicy, setDraftPolicy] = useState({ interaction_mode: "agent", permission_mode: "default" });
  const defaultExecution = useRef<ExecutionMode>("sandbox");
  const draftPermissionChosen = useRef(false);
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;
  const workspaceId = useRef<string | null>(null);
  const launchId = useRef<string | null>(null);
  const launchRoot = useRef<string | undefined>(undefined);
  const sessionListGeneration = useRef(0);
  const workspaceSelection = useRef<Promise<unknown>>(Promise.resolve());
  const persistWorkspaceSelection = useCallback((projectId: string) => {
    workspaceSelection.current = workspaceSelection.current.catch(() => undefined)
      .then(() => api.selectWorkspace(projectId));
    workspaceSelection.current.catch((error) => { if (workspaceId.current === projectId) setFatal(String(error)); });
  }, []);
  const updateDraft = useCallback((sessionId: string, patch: (current: Draft) => Draft) => {
    setDrafts((current) => {
      const previous = current[sessionId] ?? emptyDraft(defaultExecution.current);
      return { ...current, [sessionId]: patch(previous) };
    });
  }, []);

  const refreshSessions = useCallback(async () => {
    const request = ++sessionListGeneration.current;
    const items = (await api.sessions(true)).map((item) => ({
      ...item,
      project_id: item.project_id ?? launchId.current ?? undefined,
      project_root: item.project_root ?? launchRoot.current,
    }));
    if (request === sessionListGeneration.current) setSessions(items);
    return items;
  }, []);

  const serverLatency = useServerLatency(booted);

  const selectedProjectId = String(workspaceId.current || project?.project_id || "");
  const capabilityCounts = useCapabilityCounts(selectedProjectId, page !== null);

  const themeFollowsSystem = useRef(false);
  useEffect(() => {
    const media = window.matchMedia?.("(prefers-color-scheme: light)");
    if (!media) return;
    const changed = () => { if (themeFollowsSystem.current) applyTheme(systemTheme()); };
    media.addEventListener?.("change", changed);
    return () => media.removeEventListener?.("change", changed);
  }, []);

  const applyTheme = (next: "dark" | "light") => {
    setTheme(next);
    paintTheme(next);
  };

  useEffect(() => { setFileFocus(null); setCallFocus(null); setInspectorTab(undefined); }, [selected]);

  const openFileAt = useCallback((path: string, line?: number) => {
    if (!selected) return;
    setFileFocus((previous) => ({ sessionId: selected, path, line, request: (previous?.request ?? 0) + 1 }));
    openInspector();
  }, [selected, openInspector]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      const binding = keyCombination(event);
      const shortcut = { ...DEFAULT_SHORTCUTS, ...shortcutOverrides.current };
      if (binding === shortcut.settings) {
        event.preventDefault();
        if (settings.openRef.current) settings.close();
        else openSettings();
        return;
      }
      if (settings.openRef.current) return;
      if (binding === shortcut.palette) {
        event.preventDefault();
        setPanel("search");
      } else if (binding === shortcut.newSession || (!shortcutOverrides.current.newSession && binding === "Mod+KeyN")) {
        event.preventDefault();
        setPage(null);
        setBrowsing("draft");
        setSelected(null);
        setState(null);
      } else if ((event.metaKey || event.ctrlKey) && event.key === ".") {
        event.preventDefault();
        const id = cancelId.current ?? crypto.randomUUID();
        cancelId.current = id;
        sendCommand({ type: "turn.cancel", command_id: id }).then((outcome) => {
          if (outcome === "accepted" || outcome === "rejected") cancelId.current = null;
        });
      } else if (binding === shortcut.sidebar) {
        event.preventDefault();
        toggleRail();
      } else if (binding === shortcut.inspector) {
        event.preventDefault();
        toggleInspector();
      } else if (binding === shortcut.terminal) {
        event.preventDefault();
        setTerminalOpen((open) => !open);
      } else if (event.key === "Escape") {
        if (panelRef.current !== null) {
          event.preventDefault();
          setPanel(null);
          return;
        }
        if (pageRef.current !== null) {
          event.preventDefault();
          setPage(null);
          return;
        }
        if (inspectorVisibility.current.compact && inspectorVisibility.current.narrow) {
          event.preventDefault();
          closeInspector();
          return;
        }
        const interaction = stateRef.current?.pending_interactions.find((item) => item.kind === "permission");
        if (interaction && browsingRef.current === "live" && interaction.choices?.some((choice) => choice.id === "deny")) {
          event.preventDefault();
          event.stopPropagation();
          respondToInteraction(interaction.request_id, "deny");
          return;
        }
        setPanel(null);
        setRailOpen(false);
        setNarrowInspector(false);
      } else if (event.altKey && event.key === "Enter") {
        const interaction = stateRef.current?.pending_interactions.find((item) => item.kind === "permission");
        if (interaction && browsingRef.current === "live" && interaction.choices?.some((choice) => choice.id === "allow_once")) {
          event.preventDefault();
          event.stopPropagation();
          respondToInteraction(interaction.request_id, "allow_once");
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);


  useEffect(() => {
    document.documentElement.classList.add("dark");
    let cancelled = false;
    bootstrap().then(async () => {
      if (cancelled) return;
      const [prefs, projectData, registry, runtimeSettings] = await Promise.all([
        api.preferences().catch(() => null),
        api.project(),
        api.workspaces().catch(() => null),
        api.runtimeSettings(null).catch(() => null),
      ]);
      if (cancelled) return;
      setSettingsView(runtimeSettings);
      if (prefs) {
        // Until a choice is saved, follow the browser's language and color scheme.
        setLocale(prefs.interface_language_saved === false ? browserLocale() : prefs.interface_language);
        themeFollowsSystem.current = prefs.theme_saved === false;
        setThemeChoice(themeFollowsSystem.current ? "system" : prefs.theme);
        applyTheme(themeFollowsSystem.current ? systemTheme() : prefs.theme);
        setInspectorOpen(prefs.inspector_open);
        applyThoughtStyle(prefs.thought_style ?? "quiet");
        const stored = parseInspectorWidth(prefs.inspector_width);
        setInspectorWidth(stored ?? defaultInspectorWidth());
        setSidebarOpen(prefs.sidebar_open ?? true);
        setSidebarWidth(parseSidebarWidth(prefs.sidebar_width) ?? SIDEBAR_WIDTH_DEFAULT);
      }
      setProject(projectData);
      // New drafts start from the user's defaults (Settings → Permissions).
      defaultExecution.current = projectData.default_execution === "host" ? "host" : "sandbox";
      if (typeof projectData.default_permission_mode === "string") {
        const permission_mode = projectData.default_permission_mode;
        setDraftPolicy((current) => ({ ...current, permission_mode }));
      }
      launchId.current = String(projectData.project_id ?? "");
      launchRoot.current = typeof projectData.project_root === "string" ? projectData.project_root : undefined;
      if (registry) {
        setWorkspaces(registry.projects.map((item) => ({
          ...item, selected: item.project_id === registry.selected_project_id,
        })));
        workspaceId.current = registry.selected_project_id;
      }
      const items = await refreshSessions();
      if (cancelled) return;
      const storageKey = String(workspaceId.current || projectData.project_id || "");
      const remembered = storageKey ? localStorage.getItem(`wright.viewed.${storageKey}`) : null;
      const ownItems = items.filter((item) => !item.project_id || item.project_id === storageKey);
      const byId = ownItems.find((item) => item.session_id === remembered);
      const latest = [...ownItems].sort((left, right) => String(right.saved_at || "").localeCompare(String(left.saved_at || "")))[0];
      const match = consoleSettings(runtimeSettings).restoreSession ? byId ?? latest : undefined;
      if (match) {
        const key = String(workspaceId.current || projectData.project_id || "");
        if (key) localStorage.setItem(`wright.viewed.${key}`, match.session_id);
        if (match.active) {
          setBrowsing("live");
          setSelected(match.session_id);
        } else {
          setBrowsing("preview");
          setSelected(match.session_id);
        }
      } else {
        setBrowsing("draft");
        setSelected(null);
      }
      setBooted(true);
    }).catch((error) => {
      if (!cancelled) setFatal(String(error));
    });
    return () => { cancelled = true; };
  }, [refreshSessions]);

  const { state, setState, stateRef, epoch, sendCommand, respondToInteraction } = useSessionStream({
    selected, browsing, setBrowsing, sessions, workspaceId, refreshSessions, draftsRef, updateDraft, setFatal,
  });

  useEffect(() => {
    if (!booted) return;
    const timer = window.setInterval(() => refreshSessions().catch(() => undefined), 5_000);
    return () => window.clearInterval(timer);
  }, [booted, refreshSessions]);

  const runtimeSaved = (view: RuntimeSettingsView) => {
    setSettingsView(view);
    const mode = view.settings.find((item) => item.key === "sandbox.default_execution")?.value;
    if (mode !== "sandbox" && mode !== "host") return;
    defaultExecution.current = mode;
    setDrafts((current) => Object.fromEntries(Object.entries(current).map(([key, draft]) => [
      key, key.startsWith("draft:") && !draft.executionModeChosen ? { ...draft, execution_mode: mode } : draft,
    ])));
  };

  const projectKey = () => String(workspaceId.current || launchId.current || "");
  const draftKey = projectKey() ? `draft:${projectKey()}` : "draft:local";
  const remember = (sessionId: string | null) => {
    const key = projectKey();
    if (!key) return;
    if (sessionId) localStorage.setItem(`wright.viewed.${key}`, sessionId);
    else localStorage.removeItem(`wright.viewed.${key}`);
  };
  const beginTurn = async (
    owner: string, commandId: string, prompt: string, attachmentIds: string[],
    documentIds: string[] = [], references: FileReference[] = [],
  ) => {
    const surface = projectKey();
    const resumeOwner = selected && browsing === "preview"
      ? sessions.find((item) => item.session_id === selected)?.project_id || state?.session.project_id || surface
      : surface;
    const generation = epoch.current;
    const current = draftsRef.current[owner] ?? emptyDraft(defaultExecution.current);
    const clientRequestId = current.clientRequestId || crypto.randomUUID();
    updateDraft(owner, (item) => ({ ...item, clientRequestId, commandId, phase: "awaiting", reason: browsing === "preview" ? tr("web.resuming_session") : tr("web.awaiting_accept") }));
    try {
      let sessionId = current.boundSessionId;
      const environment = current.environment ?? "local";
      const registered = resumeOwner;
      const foreign = Boolean(registered && launchId.current && registered !== launchId.current);
      const open = (body: Record<string, unknown>) => registered && (foreign || browsing === "preview")
        ? api.createInWorkspace(registered as string, body)
        : api.create(body);
      if (browsing === "preview" && selected) {
        const created = await open({ resume: selected, client_request_id: clientRequestId });
        sessionId = created.session.session_id;
        updateDraft(owner, (item) =>
          item.clientRequestId === clientRequestId ? { ...item, boundSessionId: sessionId } : item);
      } else if (!sessionId) {
        const created = await open({
          environment,
          execution_mode: current.execution_mode ?? "sandbox",
          client_request_id: clientRequestId,
          interaction_mode: draftPolicy.interaction_mode,
          permission_mode: draftPolicy.permission_mode,
        });
        sessionId = created.session.session_id;
        updateDraft(owner, (item) =>
          item.clientRequestId === clientRequestId ? { ...item, boundSessionId: sessionId } : item);
      }
      if (!sessionId) return "rejected" as const;
      updateDraft(owner, (item) => ({ ...item, reason: tr("web.sending_message") }));
      const imageIds = [...attachmentIds];
      const docIds = [...documentIds];
      for (const file of current.localFiles ?? []) {
        if (file.image) {
          const record = await api.uploadAttachment(sessionId, file.file) as { id: string };
          imageIds.push(record.id);
        } else {
          const record = await api.uploadDocument(sessionId, file.file);
          docIds.push(record.id);
        }
      }
      const accepted = await api.submitTurn(sessionId, {
        prompt, command_id: commandId, attachment_ids: imageIds, document_ids: docIds, references,
      });
      if (projectKey() === surface && epoch.current === generation) {
        remember(sessionId);
        setBrowsing("live");
        setSelected(sessionId);
      }
      refreshSessions().catch(() => undefined);
      if (accepted && (accepted as { duplicate?: boolean }).duplicate !== true) {
        updateDraft(owner, () => emptyDraft(defaultExecution.current));
      }
      return "accepted" as const;
    } catch (error) {
      // A 4xx answer is a definite "no" with a reason the person can act on
      // (for example: every session slot is busy). Only network failures and
      // 5xx answers leave the outcome unknown.
      const definite = error instanceof ApiError && error.status >= 400 && error.status < 500;
      const reason = error instanceof Error ? error.message : String(error);
      updateDraft(owner, (item) => item.clientRequestId === clientRequestId ? { ...item, phase: definite ? "rejected" : "unknown", reason } : item);
      return definite ? "rejected" as const : "unknown" as const;
    }
  };
  // Viewing a saved session only reads it. Settings and the working tree need its
  // runtime, so asking for them resumes it without sending anything.
  const resumeSelected = async (): Promise<string> => {
    if (!selected) throw new Error("No session is selected");
    if (browsing === "live") return selected;
    const owner = sessions.find((item) => item.session_id === selected)?.project_id
      || state?.session.project_id || projectKey();
    const body = { resume: selected, client_request_id: crypto.randomUUID() };
    const created = await (owner ? api.createInWorkspace(owner as string, body) : api.create(body));
    const sessionId = created.session.session_id;
    remember(sessionId);
    setBrowsing("live");
    setSelected(sessionId);
    refreshSessions().catch(() => undefined);
    return sessionId;
  };
  const changeModel = async (newModel: string) => {
    const sessionId = await resumeSelected().catch((error) => { setFatal(String(error)); return null; });
    const generation = epoch.current;
    if (!sessionId) return;
    try {
      await api.setModel(sessionId, newModel);
      if (epoch.current !== generation) return;
      setState((current) => current && current.session.session_id === sessionId
        ? { ...current, session: { ...current.session, model: newModel } }
        : current);
      refreshSessions().catch(() => undefined);
    } catch (error) {
      if (epoch.current === generation) setFatal(String(error));
    }
  };
  const archiveSession = async (sessionId?: string) => {
    const id = sessionId || state?.session.session_id;
    if (!id) return;
    const summary = sessions.find((item) => item.session_id === id)
      ?? (state?.session.session_id === id ? state.session : { session_id: id });
    if (!await confirmDialog({ title: tr("web.archive_title", { label: sessionTitle(summary, tr) }), message: tr("web.archive_help"), confirmLabel: tr("web.archive") })) return;
    const owner = sessions.find((item) => item.session_id === id)?.project_id
      || state?.session.project_id || workspaceId.current || undefined;
    await api.archive(id, owner);
    if (selected === id) {
      remember(null);
      setSelected(null);
      setState(null);
      setBrowsing("draft");
    }
    await refreshSessions();
  };
  const closeSession = async (session: { session_id: string }) => {
    const summary = sessions.find((item) => item.session_id === session.session_id)
      ?? (state?.session.session_id === session.session_id ? state.session : session);
    if (!await confirmDialog({ title: tr("web.close_title", { label: sessionTitle(summary, tr) }), message: tr("web.close_help"), confirmLabel: tr("web.close_session"), danger: true })) return;
    await api.close(session.session_id);
    if (selected === session.session_id) {
      setSelected(null);
      setState(null);
    }
    await refreshSessions();
  };
  const renameSession = async (session: { session_id: string; user_goal?: string }, title: string) => {
    setRenaming(null);
    const next = title;
    if (!next.trim() || next.trim() === sessionTitle(session, tr)) return;
    const owner = sessions.find((item) => item.session_id === session.session_id)?.project_id
      || workspaceId.current || undefined;
    await api.relabel(session.session_id, next.trim(), owner);
    setSessions((items) => items.map((item) =>
      item.session_id === session.session_id ? { ...item, user_goal: next.trim() } : item));
    setState((currentState) => currentState && currentState.session.session_id === session.session_id
      ? { ...currentState, session: { ...currentState.session, user_goal: next.trim() } }
      : currentState);
  };
  const selectSession = async (session: SessionSummary) => {
    const owner = session.project_id || workspaces.find((item) => item.root === session.project_root)?.project_id;
    if (owner && owner !== workspaceId.current) {
      workspaceId.current = owner;
      setWorkspaces((items) => items.map((item) => ({ ...item, selected: item.project_id === owner })));
      persistWorkspaceSelection(owner);
    }
    setPage(null);
    remember(session.session_id);
    if (session.active) setBrowsing("live");
    else setBrowsing("preview");
    if (session.session_id !== selected) setState(null);
    setSelected(session.session_id);
    setRenaming(null);
    setRailOpen(false);
    if (session.recoverable === false) {
      setFatal("This checkpoint can be read as history. Its execution directory is gone, so it cannot run again.");
    }
  };
  const applyThoughtStyle = (next: ThoughtStyle) => {
    setThoughtStyle(next);
    paintThoughtStyle(next);
  };
  const refreshConfiguration = (projectId: string | null) => {
    api.preferences().then((prefs) => {
      setLocale(prefs.interface_language_saved === false ? browserLocale() : prefs.interface_language);
      themeFollowsSystem.current = prefs.theme_saved === false;
      setThemeChoice(themeFollowsSystem.current ? "system" : prefs.theme);
      applyTheme(themeFollowsSystem.current ? systemTheme() : prefs.theme);
      applyThoughtStyle(prefs.thought_style ?? "quiet");
      setInspectorOpen(prefs.inspector_open);
      setInspectorWidth(parseInspectorWidth(prefs.inspector_width) ?? defaultInspectorWidth());
      setSidebarOpen(prefs.sidebar_open ?? true);
      setSidebarWidth(parseSidebarWidth(prefs.sidebar_width) ?? SIDEBAR_WIDTH_DEFAULT);
    }).catch(() => undefined);
    api.runtimeSettings(projectId).then(runtimeSaved).catch(() => undefined);
    api.permissionDefaults(projectId).then(({ mode }) => {
      if (!draftPermissionChosen.current) setDraftPolicy((current) => ({ ...current, permission_mode: mode }));
    }).catch(() => undefined);
  };
  const savePreference = async (patch: PreferencePatch & { inspector_width?: number }) => {
    const saved = await api.setPreference(patch);
    if (patch.thought_style) applyThoughtStyle(saved.thought_style ?? patch.thought_style);
    if (patch.theme) {
      themeFollowsSystem.current = patch.theme === "system";
      setThemeChoice(themeFollowsSystem.current ? "system" : saved.theme);
      applyTheme(themeFollowsSystem.current ? systemTheme() : saved.theme);
    }
    if (patch.inspector_open !== undefined) setInspectorOpen(saved.inspector_open);
    if (patch.interface_language) setLocale(saved.interface_language);
    if (patch.inspector_width !== undefined) {
      const stored = parseInspectorWidth(saved.inspector_width);
      setInspectorWidth(stored ?? defaultInspectorWidth());
    }
  };
  /** Explains what a rewind drops and keeps; files on disk are never restored. */
  const rewindNotes = (messageId: string) => {
    const impact = rewindImpact(state?.timeline ?? [], messageId);
    return [
      tr("web.rewind_help"),
      impact.files.length ? tr("web.rewind_files", { files: impact.files.join(", ") }) : "",
      impact.shell ? tr("web.rewind_shell") : "",
    ].filter(Boolean).join("\n\n");
  };
  /** A history preview runs nothing; rewinding one resumes the session first, keeping its id. */
  const ensureLive = async (sessionId: string) => {
    if (browsing !== "preview") return sessionId;
    const summary = sessions.find((item) => item.session_id === sessionId);
    const owner = summary?.project_id
      || state?.session.project_id || projectKey();
    const body = { resume: sessionId, client_request_id: crypto.randomUUID() };
    const created = owner ? await api.createInWorkspace(String(owner), body) : await api.create(body);
    const liveId = created.session.session_id;
    remember(liveId);
    setBrowsing("live");
    setSelected(liveId);
    return liveId;
  };
  const rewind = async (sessionId: string, messageId: string, prompt?: string) => {
    const liveId = await ensureLive(sessionId);
    const edited = prompt === undefined ? {} : { prompt };
    await api.rewind(liveId, { message_id: messageId, command_id: crypto.randomUUID(), ...edited });
    refreshSessions().catch(() => undefined);
  };
  // A preview can rewind and fork too, unless its execution directory is gone.
  const recoverable = sessions.find((item) => item.session_id === selected)?.recoverable !== false;
  const canRewrite = browsing === "live" || (browsing === "preview" && recoverable);
  const messageActions: MessageActions | undefined = state && canRewrite ? {
    regenerate: (messageId) => {
      const sessionId = state.session.session_id;
      confirmDialog({ title: tr("web.regenerate_title"), message: rewindNotes(messageId), confirmLabel: tr("web.regenerate") })
        .then((ok) => ok ? rewind(sessionId, messageId) : undefined)
        .catch((error) => setFatal(String(error)));
    },
    edit: (messageId, text) => {
      const sessionId = state.session.session_id;
      promptDialog({ title: tr("web.edit_title"), message: rewindNotes(messageId), initial: text, multiline: true, confirmLabel: tr("web.resend") })
        .then((edited) => edited !== null && edited.trim() && edited !== text
          ? rewind(sessionId, messageId, edited) : undefined)
        .catch((error) => setFatal(String(error)));
    },
    fork: (replyId) => {
      const sessionId = state.session.session_id;
      confirmDialog({ title: tr("web.fork_title"), message: tr("web.fork_help"), confirmLabel: tr("web.fork") })
        .then((ok) => {
          if (!ok) return;
          return api.fork(sessionId, replyId).then((snapshot) => {
            const forkId = snapshot.session.session_id;
            remember(forkId);
            setBrowsing("live");
            setSelected(forkId);
            refreshSessions().catch(() => undefined);
          });
        })
        .catch((error) => setFatal(String(error)));
    },
  } : undefined;

  const execution = state?.session.execution ?? state?.session.status;
  const running = execution === "running" || execution === "waiting_for_input";
  const directoryQueued = execution === "queued";
  const composerOwner = selected && browsing !== "draft" ? selected : draftKey;
  const draft = drafts[composerOwner] ?? emptyDraft(defaultExecution.current);
  const selectedWorkspace = workspaces.find((item) => item.project_id === workspaceId.current);
  const branch = String(state?.session.branch_name ?? (workspaceId.current === launchId.current ? project?.branch : "") ?? "");
  const dirty = workspaceId.current === launchId.current ? Number(project?.uncommitted_count ?? 0) : 0;
  const projectName = String(selectedWorkspace?.name ?? project?.name ?? tr("web.local"));
  const launchProject = String(project?.project_id ?? "");
  // Sessions waiting on the person, counted in the tab title so a background tab still asks.
  useEffect(() => {
    document.title = tabTitle(sessions, state);
  }, [sessions, state]);

  if (fatal && !project) return <main className="fatal"><Warning size={28} /><h1>{tr("web.fatal_title")}</h1><p>{fatal}</p><button className="button primary" onClick={() => location.reload()}>{tr("web.reload")}</button></main>;
  const connection = state?.connection ?? (booted ? "idle" : "connecting");
  const agentStatus = state?.session.agent_status;
  const statusClass = state?.pending_interactions.length
    ? "waiting"
    : execution === "waiting_for_input" ? "waiting-input"
      : execution === "queued" ? "queued"
        : execution === "cancelling" ? "cancelling"
          : execution === "failed" || agentStatus === "failed" || agentStatus === "interrupted" ? "failed"
            : execution === "cancelled" || agentStatus === "cancelled" ? "cancelled"
              : execution === "completed" || agentStatus === "completed" ? "completed"
                : running ? "running" : "";
  const terminalAgentStatus = agentStatus === "completed" || agentStatus === "failed" || agentStatus === "cancelled" || agentStatus === "interrupted";
  const displayStatus = execution === "idle" && terminalAgentStatus ? agentStatus : execution;
  // Idle and finished turns are already visible in the sidebar; the top bar only speaks up when something is happening.
  const statusVisible = Boolean(state?.pending_interactions.length) || ["waiting", "waiting-input", "queued", "cancelling", "failed", "running"].includes(statusClass)
    || connection === "disconnected" || connection === "reconnecting";
  const statusText = state?.pending_interactions.length
    ? tr("web.permission_required")
    : displayStatus ? tr(`web.status.${displayStatus}`) : tr(`web.connection.${connection}`);
  const breakdown = state?.context_breakdown;
  // The session list refreshes on its own, so a title named after the first turn shows up here too.
  const listed = state ? sessions.find((item) => item.session_id === state.session.session_id) : undefined;
  const headerTitle = state ? sessionTitle(listed?.user_goal ? { ...state.session, user_goal: listed.user_goal } : state.session, tr) : "";
  const railExpanded = compactViewport ? railOpen : sidebarOpen;
  const railToggle = <button type="button" className={`icon-button icon-btn rail-toggle${railExpanded && !compactViewport ? " on" : ""}`} onClick={toggleRail} aria-label={tr(railExpanded ? "web.close_sessions" : "web.open_sessions")} aria-expanded={railExpanded} title={tr("web.toggle_sessions_title")}><SidebarIcon /></button>;
  const inspectorShown = compactViewport ? inspectorOpen && narrowInspector : inspectorOpen;
  const statusPill = statusVisible ? <span className={`top-agent-state run-pill ${statusClass === "running" ? "running" : statusClass === "waiting" || statusClass === "waiting-input" || statusClass === "queued" ? "waiting" : statusClass}`} role="status"><span className="dot" />{statusText}</span> : null;
  const liveMcp = browsing === "live" && state?.mcp_servers && state.session.project_id === selectedProjectId
    ? { id: state.session.session_id, servers: state.mcp_servers } : undefined;
  const branchChip = branch ? <span className="branch-pill chip" title={branch}><GitBranch size={12} /><span>{branch}</span>{dirty > 0 ? <span className="dirty">{tr("web.uncommitted", { count: dirty })}</span> : null}</span> : null;
  return <div className="app-viewport" data-code-wrap={ui.codeWrap || undefined}
    style={{ "--message-font-size": `${ui.messageSize}px` } as CSSProperties}>
    <div
      className="workspace-grid"
      inert={settings.shown}
      data-inspector={!page && state && selected && inspectorOpen ? "open" : "closed"}
      data-sidebar={sidebarOpen ? "open" : "closed"}
      style={{ "--inspector-width": `${inspectorWidth}px`, "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}
    >
      <SessionRail
        projectName={projectName}
        projectRoot={String(selectedWorkspace?.root ?? project?.project_root ?? "")}
        search={<button type="button" className="search-trigger sb-search" onClick={() => setPanel("search")}><MagnifyingGlass size={14} className="ic" /><span>{tr("web.search_bar")}</span><kbd className="kbd">{tr("web.shortcut_key", { key: "K" })}</kbd></button>}
        footer={<><button type="button" className="icon-button" title={tr("web.theme")} aria-label={tr("web.theme")} onClick={() => savePreference({ theme: theme === "dark" ? "light" : "dark" }).catch((error) => setFatal(String(error)))}>{theme === "dark" ? <Icon name="sun" /> : <Icon name="moon" />}</button>
          <button type="button" className="icon-button icon-btn settings-trigger" aria-haspopup="dialog"
            aria-expanded={settings.shown} aria-label={tr("web.settings")} title={tr("web.settings")}
            onClick={(event) => openSettings(undefined, event.currentTarget)}><Icon name="sliders" /></button>
        </>}
        sessions={sessions}
        selected={page ? null : selected}
        onSelect={(session) => selectSession(session).catch((error) => setFatal(String(error)))}
        onCreate={() => { setPage(null); setBrowsing("draft"); setSelected(null); setState(null); remember(null); }}
        open={railOpen}
        collapsed={!sidebarOpen && !compactViewport}
        connectionLatency={serverLatency}
        workspaces={workspaces}
        onSelectWorkspace={(projectId) => {
          workspaceId.current = projectId;
          setWorkspaces((current) => current.map((row) => ({ ...row, selected: row.project_id === projectId })));
          setSelected(null); setState(null); setBrowsing("draft"); setFileFocus(null); setRailOpen(false);
          persistWorkspaceSelection(projectId);
        }}
        onRegisterWorkspace={() => setAddingWorkspace(true)}
        onUnregisterWorkspace={(target) => {
          confirmDialog({ title: tr("web.unregister_confirm", { name: target.name }), message: tr("web.unregister_help"), confirmLabel: tr("web.unregister_workspace"), danger: true }).then((ok) => {
            if (!ok) return;
            return api.unregisterWorkspace(target.project_id).then(() => api.workspaces()).then((registry) => {
              setWorkspaces(registry.projects.map((item) => ({
          ...item, selected: item.project_id === registry.selected_project_id,
        })));
              workspaceId.current = registry.selected_project_id;
              setSelected(null); setState(null); setBrowsing("draft"); setFileFocus(null);
              return refreshSessions();
            });
          }).catch((error) => setFatal(String(error)));
        }}
        renaming={renaming}
        onRenameStart={(session) => setRenaming(session.session_id)}
        onRenameCancel={() => setRenaming(null)}
        onRenameSubmit={(session, title) => renameSession(session, title).catch((error) => setFatal(String(error)))}
        onArchive={(session) => archiveSession(session.session_id).catch((error) => setFatal(String(error)))}
        onClose={(session) => closeSession(session).catch((error) => setFatal(String(error)))}
        nav={<>
          <button type="button" className={`nav-row${page === "memory" ? " selected" : ""}`} aria-current={page === "memory" ? "page" : undefined} onClick={() => { setPage("memory"); setRailOpen(false); }}><Brain size={14} />{tr("web.memory")}{capabilityCounts.memory !== null && capabilityCounts.memory > 0 && <span className="nav-count">{capabilityCounts.memory}</span>}</button>
          <button type="button" className={`nav-row${page === "rules" ? " selected" : ""}`} aria-current={page === "rules" ? "page" : undefined} onClick={() => { setPage("rules"); setRailOpen(false); }}><Scroll size={14} />{tr("web.rules")}{capabilityCounts.rules !== null && capabilityCounts.rules > 0 && <span className="nav-count">{capabilityCounts.rules}</span>}</button>
          <button type="button" className={`nav-row${page === "schedules" ? " selected" : ""}`} aria-current={page === "schedules" ? "page" : undefined} onClick={() => { setPage("schedules"); setRailOpen(false); }}><Clock size={14} />{tr("web.schedules")}{capabilityCounts.schedules !== null && capabilityCounts.schedules > 0 && <span className="nav-count">{capabilityCounts.schedules}</span>}</button>
        </>}
      >
        {!workspaces.length && <p className="empty-small">{tr("web.launch_project")}</p>}
      </SessionRail>
      {sidebarOpen && !compactViewport ? <ResizeHandle
        width={sidebarWidth}
        min={SIDEBAR_WIDTH_MIN}
        max={SIDEBAR_WIDTH_MAX}
        edge="end"
        className="sidebar-resize-handle"
        resizingClass="sidebar-resizing"
        label={tr("web.resize_sessions")}
        hint={tr("web.resize_inspector_hint")}
        clamp={(next) => clampSidebarWidth(next)}
        reset={() => SIDEBAR_WIDTH_DEFAULT}
        onWidthChange={setSidebarWidth}
        onCommit={commitSidebarWidth}
      /> : null}
      {page ? <main className="conversation capability-main">
        <div className="capability-rail">{railToggle}</div>
        {page === "memory" && <MemoryPage projectId={selectedProjectId || null} />}
        {page === "rules" && <RulesPage projectId={selectedProjectId || null} />}
        {page === "schedules" && <SchedulesPage sessionId={selected} projectId={selectedProjectId || null} />}
      </main> : <main className="conversation">
        {state ? <>
          <header className="conversation-head topbar">
            {railToggle}
            <div className="task-heading crumbs">
              <span className="head-crumb repo" title={projectName}>{projectName}</span>
              <span className="head-sep sep" aria-hidden="true">/</span>
              <HeaderTitle
                key={state.session.session_id}
                value={headerTitle}
                hint={tr("web.rename_click")}
                editRef={beginHeaderRename}
                onBegin={() => setRenaming(null)}
                onCommit={(title) => renameSession(state.session, title).catch((error) => setFatal(String(error)))}
              />
              {branchChip}
            </div>
            <span className="spacer" />
            <div className="task-status">
              {statusPill}
              <button type="button" className="icon-button icon-btn" aria-label={tr("web.copy_conversation")} title={tr("web.copy_conversation")} onClick={() => { navigator.clipboard?.writeText(conversationMarkdown(headerTitle, state.timeline || [], tr)).catch(() => undefined); }}><CopyIcon /></button>
              <button type="button" className="icon-button icon-btn" aria-label={tr("web.export_conversation")} title={tr("web.export_conversation")} onClick={() => {
                const timeline = state.timeline || [];
                if (!timeline.some((item) => item.kind === "text" && item.text?.trim())) return;
                downloadText(markdownFileName(headerTitle), conversationMarkdown(headerTitle, timeline, tr));
              }}><ShareIcon /></button>
              <button type="button" className={`icon-button icon-btn${terminalOpen ? " on" : ""}`}
                aria-label={tr("web.terminal.title")} aria-expanded={terminalOpen}
                onClick={() => setTerminalOpen((open) => !open)}><Icon name="terminal" /></button>
              {selected && <button type="button" className={`icon-button icon-btn${inspectorShown ? " on" : ""}`} aria-label={tr(inspectorShown ? "web.close_inspector" : "web.open_inspector")} aria-expanded={inspectorShown} aria-controls="workspace-inspector" title={tr(inspectorShown ? "web.close_inspector" : "web.open_inspector")} onClick={toggleInspector}><PanelIcon /></button>}
            </div>
          </header>
          <OpenFileContext.Provider value={openFileAt}>
          <Timeline
            key={state.session.session_id}
            state={state}
            restoreScroll={ui.restoreSession}
            revealCall={callFocus?.sessionId === state.session.session_id ? callFocus : null}
            messageActions={messageActions}
            onViewChanges={() => {
              setInspectorTab((previous) => ({ tab: "changes", request: (previous?.request ?? 0) + 1 }));
              openInspector();
            }}
            onSuggest={(text) => updateDraft(state.session.session_id, (current) => ({ ...current, prompt: text }))}
          >
          {(jump) => <>
          {browsing === "preview" && <p className="hint conversation-footnote">{state.session.recoverable === false ? tr("web.history_unavailable") : tr("web.history_view")}</p>}
          {browsing === "live" && state.pending_interactions.length > 0 && (
            <InteractionDock
              sessionId={state.session.session_id}
              pending={state.pending_interactions}
              root={state.session.execution_root}
              respond={(requestId, answer) => respondToInteraction(requestId, answer)}
            />
          )}
          <div className="composer-wrap">
            <div className="composer-inner">
            {jump}
            {browsing === "live" && <RunStatus state={state} onStop={() => {
              const id = cancelId.current ?? crypto.randomUUID();
              cancelId.current = id;
              sendCommand({ type: "turn.cancel", command_id: id }).then((outcome) => {
                if (outcome === "accepted" || outcome === "rejected") cancelId.current = null;
              }).catch(() => undefined);
            }} />}
            {browsing === "live" && <QueuedCommands items={state.queued_commands} onCancel={(targetCommandId) => {
              const id = crypto.randomUUID();
              sendCommand({ type: "turn.cancel_queued", command_id: id, target_command_id: targetCommandId }).catch(() => undefined);
            }} />}
            <Composer
              key={state.session.session_id}
              sendWithModifier={ui.sendWithModifier}
              sessionId={state.session.session_id}
              context={typeof breakdown?.total === "number" && <ContextRing total={breakdown.used ?? breakdown.total} limit={breakdown.limit} onClick={() => {
                setInspectorTab((previous) => ({ tab: "context", request: (previous?.request ?? 0) + 1 }));
                openInspector();
              }} />}
              projectId={projectKey() || null}
              deferUploads={browsing === "preview"}
              connection={browsing === "preview" ? "connected" : (state.session.lifecycle === "closing" || state.session.lifecycle === "closed" || state.session.status === "closing" || state.session.status === "closed" ? "closed" : state.connection)}
              draft={draft}
              updateDraft={updateDraft}
              running={Boolean(running || directoryQueued)}
              models={Array.isArray(project?.models) ? project.models as string[] : []}
              currentModel={state.session.model ?? ""}
              modelOverview={settingsView?.models}
              onManageModels={() => openSettings("models")}
              onModel={(model) => changeModel(model).catch((error) => setFatal(String(error)))}
              interactionMode={state.session.interaction_mode ?? "agent"}
              permissionMode={state.session.permission_mode ?? "default"}
              executionMode={state.session.execution_mode ?? "sandbox"}
              onPolicy={async (body) => {
                const sessionId = await resumeSelected();
                await api.policy(sessionId, body);
                setState((current) => {
                  if (!current || current.session.session_id !== sessionId) return current;
                  const interaction = body.interaction_mode;
                  const permission = body.permission_mode;
                  return {
                    ...current,
                    session: {
                      ...current.session,
                      ...(interaction === "agent" || interaction === "plan" || interaction === "ask" ? { interaction_mode: interaction } : {}),
                      ...(permission ? { permission_mode: permission } : {}),
                    },
                  };
                });
              }}
              submit={(commandId, prompt, attachmentIds, documentIds, references) => browsing === "live"
                ? sendCommand({ type: "turn.submit", command_id: commandId, prompt, attachment_ids: attachmentIds, document_ids: documentIds ?? [], references: references ?? [] })
                : beginTurn(composerOwner, commandId, prompt, attachmentIds, documentIds ?? [], references ?? [])}
              cancel={async () => {
                const id = cancelId.current ?? crypto.randomUUID();
                cancelId.current = id;
                const outcome = await sendCommand({ type: "turn.cancel", command_id: id });
                if (outcome === "accepted" || outcome === "rejected") cancelId.current = null;
              }}
              cancelAll={async () => {
                const id = crypto.randomUUID();
                await sendCommand({ type: "turn.cancel_all", command_id: id });
              }}
            />
            <ComposerHints />
            </div>
          </div>
          </>}
          </Timeline>
          </OpenFileContext.Provider>
          {terminalOpen && <ConsoleTerminal state={state} placement={compactViewport ? "right" : ui.terminalDock}
            close={() => setTerminalOpen(false)} />}
        </> : selected ? <p className="hint" role="status">{tr("web.loading_session")}</p> : <>
          <div className="conversation-head topbar">{railToggle}<div className="task-heading crumbs"><h1>{tr("web.no_session")}</h1>{branchChip}</div></div>
          <div className="conversation-body welcome-body">
          <div className="conversation-scroll">
          <div className="conversation-main">
          <div className="timeline welcome-pane empty">
            <span className="welcome-mark logo" aria-hidden="true"><LogoMark size={24} /></span>
            <h1 className="welcome-title">{tr("web.welcome_today")}</h1>
            <p className="hint">{tr("web.welcome_help", { name: projectName })}</p>
            <div className="welcome-starters sugs">
              {([
                ["explain", Compass],
                ["fix_test", Bug],
                ["review", BookOpen],
                ["tests", Lightning],
              ] as const).map(([key, Icon]) => <button type="button" key={key} className="welcome-starter sug" onClick={() => updateDraft(draftKey, (current) => ({ ...current, prompt: tr(`web.starter.${key}.prompt`) }))}>
                <b><Icon className="ic" size={15} aria-hidden="true" />{tr(`web.starter.${key}.title`)}</b>
                <span>{tr(`web.starter.${key}.help`)}</span>
              </button>)}
            </div>
            <EnvironmentChoice sessionId={draftKey} draft={draft} updateDraft={updateDraft} git={Boolean(project?.git)} workLabel={selectedWorkspace?.root ?? (typeof project?.project_root === "string" ? project.project_root : "")} />
          </div>
          <div className="composer-wrap">
            <div className="composer-inner">
            <Composer
              key={draftKey}
              sendWithModifier={ui.sendWithModifier}
              sessionId={draftKey}
              projectId={projectKey() || null}
              deferUploads
              connection="connected"
              draft={draft}
              updateDraft={updateDraft}
              running={false}
              models={Array.isArray(project?.models) ? project.models as string[] : []}
              currentModel={String(project?.default_model ?? "")}
              interactionMode={draftPolicy.interaction_mode}
              permissionMode={draftPolicy.permission_mode}
              executionMode={draft.execution_mode ?? "sandbox"}
              onPolicy={async (body) => {
                if (body.permission_mode) draftPermissionChosen.current = true;
                setDraftPolicy((current) => ({ ...current, ...body }));
              }}
              submit={(commandId, prompt, attachmentIds, documentIds, references) =>
                beginTurn(draftKey, commandId, prompt, attachmentIds, documentIds ?? [], references ?? [])}
              cancel={async () => undefined}
            />
            <ComposerHints />
            </div>
          </div>
          </div>
          </div>
          </div>
        </>}
      </main>}
      {!page && state && selected && inspectorOpen && !compactViewport ? (
        <InspectorResizeHandle width={inspectorWidth}
          onWidthChange={setInspectorWidth} onCommit={commitInspectorWidth} />
      ) : null}
      {!page && state && selected ? <Inspector key={selected} state={state} onPermissionSettings={() => openSettings("permissions")}
        respondToApproval={browsing === "live" ? respondToInteraction : undefined} sessionId={selected} open={compactViewport ? inspectorOpen && narrowInspector : inspectorOpen} narrow={compactViewport && narrowInspector} focusPath={fileFocus?.sessionId === selected ? fileFocus.path : null} focusLine={fileFocus?.sessionId === selected ? fileFocus.line : undefined} focusRequest={fileFocus?.request} tabRequest={inspectorTab} close={closeInspector} showCall={(callId) => {
        setCallFocus((previous) => ({ sessionId: selected, callId, request: (previous?.request ?? 0) + 1 }));
        // On narrow screens the inspector covers the conversation.
        if (compactViewport) closeInspector();
      }} showMessage={(target) => {
        setCallFocus((previous) => ({ sessionId: selected, ...target, request: (previous?.request ?? 0) + 1 }));
        if (compactViewport) closeInspector();
      }} onResume={resumeSelected} onFeedback={(feedback) => {
        const owner = selected;
        updateDraft(owner, (current) => ({ ...current, prompt: `${current.prompt.trimEnd()}${current.prompt.trim() ? "\n\n" : ""}${feedback}` }));
        if (compactViewport) closeInspector();
        requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>(".composer textarea")?.focus());
      }} onReference={(path) => {
        const owner = selected;
        const name = path.split("/").pop() || path;
        const project_id = selectedProjectId;
        updateDraft(owner, (current) => {
          const references = current.references ?? [];
          if (references.some((item) => item.path === path)) return current;
          return { ...current, references: [...references, { kind: "file", path, name, project_id }] };
        });
        if (compactViewport) closeInspector();
        requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>(".composer textarea")?.focus());
      }} /> : null}
    </div>
    {railOpen && <button className="sidebar-backdrop" aria-label={tr("web.close_sessions")} onClick={() => setRailOpen(false)} />}
    {state && selected && inspectorOpen && narrowInspector && compactViewport && <button className="inspector-backdrop" aria-label={tr("web.close_inspector")} onClick={closeInspector} tabIndex={-1} />}
    {fatal && project && <div className="toast" role="alert"><Warning size={16} /><span>{fatal}</span><button className="icon-button" onClick={() => setFatal("")} aria-label={tr("web.dismiss")}><X size={14} /></button></div>}
    {panel === "search" && <SearchDialog sessionId={browsing === "live" ? selected : null} projectId={workspaceId.current || launchProject || null} previewFiles={!selected} close={() => setPanel(null)} openFile={(path) => {
      if (!selected) return;
      setFileFocus((previous) => ({ sessionId: selected, path, request: (previous?.request ?? 0) + 1 }));
      setPanel(null); openInspector();
    }} openSession={async (sessionId) => {
      const session = sessions.find((item) => item.session_id === sessionId)
        ?? (await refreshSessions()).find((item) => item.session_id === sessionId);
      if (!session) { setFatal("This task is no longer available."); return; }
      await selectSession(session); setPanel(null);
    }} openSettings={openSettings} />}
    {settings.mounted && <SettingsPage key={settings.generation} theme={themeChoice} onRuntimeSaved={runtimeSaved}
      onConfigurationApplied={() => refreshConfiguration(selectedProjectId || null)}
      onPermissionDefault={(permission_mode) => {
        if (!draftPermissionChosen.current) setDraftPolicy((current) => ({ ...current, permission_mode }));
      }}
      thoughtStyle={thoughtStyle} inspectorOpen={inspectorOpen} liveMcp={liveMcp}
      save={savePreference} projectId={selectedProjectId || null} section={settings.section}
      shown={settings.shown} onSection={settings.setSection} onClose={settings.close} />}
    {addingWorkspace && <AddWorkspaceDialog close={() => setAddingWorkspace(false)} register={async (path) => {
      await api.registerWorkspace(path);
      const registry = await api.workspaces();
      setWorkspaces(registry.projects.map((item) => ({ ...item, selected: item.project_id === workspaceId.current })));
      await refreshSessions();
    }} />}
    <DialogHost />
  </div>;
}
