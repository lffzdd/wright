import type {
  ChatGPTLogin,
  ChangeAction, ContextDetail, ContextDetailQuery, ContextRequest, RecordedRequest, SkillView, ChangeActionResult,
  ChangePatch,
  ChangesSummary, ConfigFileView, ExecutionMode, FolderListing, GitChangeScope, GitStatus, Grants, HookRun, HooksView,
  KnowledgeSearchView, KnowledgeStatusView, KnowledgeWhere,
  McpConfigView, McpServerForm, ModelUsageView, PermissionDefaultsView,
  BackgroundView, PhoneInvitation, RemoteView,
  Marketplace, PluginOutcome, PluginRow, ProjectHooksView, UserBrowserView, WorktreeSetupView, ProviderForm,
  ProviderStatus, ReasoningEffort, ReviewSummary, RewindFiles, RuntimeSettingsView, SandboxStatus, SecretPlace,
  SecretsView,
  SessionPanels, SessionSummary, SideSummary,
  SettingScope, SkillFileRow, SkillFileView,
  SkillSwitchesView, Snapshot, SubagentMerge, SubagentTimeline, UserTerminal, UserTerminalsView,
  GoalAction, SessionGoal,
} from "./types";
import { present } from "./i18n";
import type { ThoughtStyle } from "./thoughtStyle";
import type { TurnSteps } from "./turnSteps";
import { transport } from "./transport";

function sessionRead(id: string, resource: string, projectId?: string) {
  const path = `/api/v1/sessions/${id}/${resource}`;
  if (!projectId) return path;
  return `${path}${resource.includes("?") ? "&" : "?"}project_id=${encodeURIComponent(projectId)}`;
}

export class ApiError extends Error {
  constructor(message: string, public status: number, public latest?: Grants) { super(message); }
}

/** The reason in an error answer. A common failure has a code, explained in the interface language. */
export async function readFailure(response: Response): Promise<{ message: string; latest?: Grants }> {
  const { detail } = await response.json().catch(() => ({ detail: response.statusText }));
  const message = String(detail?.message ?? detail ?? response.statusText);
  return { message: present(detail?.code, detail?.params, message), latest: detail?.latest };
}

export async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await transport().request(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!response.ok) {
    const { message, latest } = await readFailure(response);
    throw new ApiError(message, response.status, latest);
  }
  return response.json() as Promise<T>;
}

/** Signs in with the token of the address; false when the address has none. */
export async function bootstrap(): Promise<boolean> {
  const params = new URLSearchParams(location.hash.slice(1));
  const token = params.get("bootstrap");
  if (!token) return false;
  await json("/api/v1/auth/exchange", { method: "POST", body: JSON.stringify({ token }) });
  params.delete("bootstrap");
  setFragment(params);
  return true;
}

/** The session Wright was started with, named in the address until it is shown; empty without one. */
export function takeStartSession(): string {
  const params = new URLSearchParams(location.hash.slice(1));
  const session = params.get("session") ?? "";
  params.delete("session");
  setFragment(params);
  return session;
}

function setFragment(params: URLSearchParams): void {
  const rest = String(params);
  history.replaceState(null, "", `${location.pathname}${location.search}${rest ? `#${rest}` : ""}`);
}

function settingsPath(projectId: string | null): string {
  return projectId ? `/api/v1/workspaces/${encodeURIComponent(projectId)}/settings` : "/api/v1/settings";
}

export const api = {
  configFile: (projectId: string | null, key: string) =>
    json<ConfigFileView>(`${settingsPath(projectId)}/files/${encodeURIComponent(key)}`),
  openConfigFile: (projectId: string | null, key: string) =>
    json<{ key: string; opened: "file" | "folder"; folder?: string }>(
      `${settingsPath(projectId)}/files/${encodeURIComponent(key)}/open`, { method: "POST" }),
  exportConfiguration: (projectId: string | null, categories: string[]) =>
    json<Record<string, unknown>>(`${settingsPath(projectId)}/configuration`, {
      method: "POST", body: JSON.stringify({ operation: "export", categories }),
    }),
  applyConfiguration: (projectId: string | null, body: {
    operation: "import" | "reset"; categories: string[]; document?: unknown; revision?: string;
  }) => json<{ revision: string; files: string[]; changes: Array<{ path: string; keys: string[] }>; applied: boolean }>(`${settingsPath(projectId)}/configuration`, {
    method: "POST", body: JSON.stringify(body),
  }),
  modelUsage: () => json<ModelUsageView>("/api/v1/settings/usage"),
  knowledgeStatus: (projectId: string | null) => json<KnowledgeStatusView>(`${settingsPath(projectId)}/knowledge/status`),
  /** Starts indexing in the background. */
  knowledgeIndex: (projectId: string | null, rebuild = false) => json<KnowledgeStatusView>(
    `${settingsPath(projectId)}/knowledge/index`, { method: "POST", body: JSON.stringify({ rebuild }) },
  ),
  addKnowledge: (
    projectId: string | null, where: KnowledgeWhere, source: { path: string } | { url: string },
  ) => json<KnowledgeStatusView>(
    `${settingsPath(projectId)}/knowledge/sources`, { method: "POST", body: JSON.stringify({ where, ...source }) },
  ),
  removeKnowledge: (projectId: string | null, where: KnowledgeWhere, id: string) => json<KnowledgeStatusView>(
    `${settingsPath(projectId)}/knowledge/sources/remove`, { method: "POST", body: JSON.stringify({ where, id }) },
  ),
  uploadKnowledge: async (projectId: string | null, where: KnowledgeWhere, name: string, file: File) => {
    const body = new FormData();
    body.append("where", where);
    body.append("name", name);
    body.append("file", file);
    const response = await transport().request(`${settingsPath(projectId)}/knowledge/files`, { method: "POST", credentials: "same-origin", body });
    if (!response.ok) throw new Error((await readFailure(response)).message);
  },
  knowledgeSearch: (projectId: string | null, query: string, topK = 5) => json<KnowledgeSearchView>(
    `${settingsPath(projectId)}/knowledge/search`, { method: "POST", body: JSON.stringify({ query, top_k: topK }) },
  ),
  release: () => json<{ current: string; latest: string | null; available: boolean; url?: string }>("/api/v1/settings/release"),
  health: () => json<{ ok: boolean }>("/api/v1/health", { cache: "no-store" }),
  preferences: () => json<{
    interface_language: string;
    interface_language_saved?: boolean;
    theme_saved?: boolean;
    supported: Array<{ id: string; label: string }>;
    note: string;
    theme: "dark" | "light";
    inspector_open: boolean;
    inspector_width: number | null;
    sidebar_open?: boolean;
    sidebar_width?: number | null;
    thought_style?: ThoughtStyle;
    turn_steps?: TurnSteps;
  }>("/api/v1/preferences"),
  setPreference: (body: {
    interface_language?: string; theme?: "dark" | "light" | "system"; inspector_open?: boolean; inspector_width?: number;
    sidebar_open?: boolean; sidebar_width?: number; thought_style?: ThoughtStyle; turn_steps?: TurnSteps;
  }) => json<{
    interface_language: string;
    theme: "dark" | "light";
    inspector_open: boolean;
    inspector_width: number | null;
    sidebar_open?: boolean;
    sidebar_width?: number | null;
    thought_style?: ThoughtStyle;
    turn_steps?: TurnSteps;
  }>("/api/v1/preferences", { method: "PUT", body: JSON.stringify(body) }),
  project: () => json<Record<string, unknown>>("/api/v1/project"),
  // Without a project only the user settings file is in play.
  runtimeSettings: (projectId: string | null) => json<RuntimeSettingsView>(settingsPath(projectId)),
  setRuntimeSetting: (projectId: string | null, body: { scope: SettingScope; key: string; value: unknown }) => json<RuntimeSettingsView>(settingsPath(projectId), { method: "PUT", body: JSON.stringify(body) }),
  secrets: () => json<SecretsView>("/api/v1/settings/secrets"),
  chatgptLogin: () => json<ChatGPTLogin>("/api/v1/settings/chatgpt/login", { method: "POST", body: JSON.stringify({}) }),
  chatgptLogout: () => json<{ connected: boolean; sharing: boolean; email: string; usage_url: string }>(
    "/api/v1/settings/chatgpt",
    { method: "DELETE" },
  ),
  addProvider: (body: ProviderForm) => json<ProviderStatus>("/api/v1/settings/providers", { method: "POST", body: JSON.stringify(body) }),
  updateProvider: (id: string, body: Partial<Pick<ProviderStatus, "name" | "base_url" | "protocol" | "enabled">>) =>
    json<ProviderStatus>(`/api/v1/settings/providers/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) }),
  removeProvider: (id: string) => json<{ ok: boolean }>(`/api/v1/settings/providers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  refreshProviderModels: (id: string) => json<{ count: number; fetched_at: number; error: string | null }>(
    `/api/v1/settings/providers/${encodeURIComponent(id)}/models`, { method: "POST", body: JSON.stringify({}) },
  ),
  // A null or empty value removes the key. The response never carries a value.
  moveSecrets: (to: SecretPlace) => json<SecretsView>("/api/v1/settings/secrets/move", { method: "POST", body: JSON.stringify({ to }) }),
  setSecret: (name: string, value: string | null) => json<SecretsView>(`/api/v1/settings/secrets/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ value }) }),
  permissionDefaults: (projectId: string | null) => json<PermissionDefaultsView>(`${settingsPath(projectId)}/permissions`),
  setReadOnlyCommands: (projectId: string | null, enabled: boolean) => json<PermissionDefaultsView>(
    `${settingsPath(projectId)}/permissions/read-only-commands`, { method: "PUT", body: JSON.stringify({ enabled }) }),
  setPermissionMode: (projectId: string | null, mode: string) => json<PermissionDefaultsView>(`${settingsPath(projectId)}/permissions/mode`, { method: "PUT", body: JSON.stringify({ mode }) }),
  addPermissionRule: (projectId: string | null, body: { effect: "deny" | "ask"; scope: SettingScope; text: string }) => json<PermissionDefaultsView>(`${settingsPath(projectId)}/permissions/rules`, { method: "POST", body: JSON.stringify(body) }),
  addPermissionAllow: (projectId: string | null, scope: SettingScope, resource: Record<string, unknown>) =>
    json<PermissionDefaultsView>(`${settingsPath(projectId)}/permissions/allow`, {
      method: "POST", body: JSON.stringify({ scope, resource, confirm: true }),
    }),
  removePermissionRule: (projectId: string | null, scope: string, id: string) => json<PermissionDefaultsView>(`${settingsPath(projectId)}/permissions/rules/${encodeURIComponent(scope)}/${encodeURIComponent(id)}`, { method: "DELETE" }),
  skillSwitches: (projectId: string | null) => json<SkillSwitchesView>(`${settingsPath(projectId)}/skills`),
  setSkillSwitch: (projectId: string | null, id: string, enabled: boolean) => json<SkillSwitchesView>(`${settingsPath(projectId)}/skills/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify({ enabled }) }),
  remote: () => json<RemoteView>("/api/v1/settings/remote"),
  changeRemote: (body: { enabled?: boolean; relay?: string; password?: string }) =>
    json<RemoteView>("/api/v1/settings/remote", { method: "PUT", body: JSON.stringify(body) }),
  invitePhone: () => json<PhoneInvitation>("/api/v1/settings/remote/invitation", { method: "POST" }),
  removePhone: (id: string) => json<RemoteView>(
    `/api/v1/settings/remote/devices/${encodeURIComponent(id)}`, { method: "DELETE" }),
  background: () => json<BackgroundView>("/api/v1/settings/background"),
  changeBackground: (body: { running?: boolean; at_login?: boolean }) =>
    json<BackgroundView>("/api/v1/settings/background", { method: "PUT", body: JSON.stringify(body) }),
  userBrowser: () => json<UserBrowserView>("/api/v1/settings/browser"),
  setUpUserBrowser: () => json<UserBrowserView>("/api/v1/settings/browser", { method: "POST" }),
  removeUserBrowser: () => json<UserBrowserView>("/api/v1/settings/browser", { method: "DELETE" }),
  plugins: () => json<{ plugins: PluginRow[] }>("/api/v1/settings/plugins"),
  installPlugin: (body: { source: string; name?: string; agreed?: string[]; seen?: boolean }) =>
    json<PluginOutcome>("/api/v1/settings/plugins", { method: "POST", body: JSON.stringify(body) }),
  previewPlugin: (body: { source: string; name: string }) =>
    json<{ plugin: PluginRow }>("/api/v1/settings/plugins/preview", { method: "POST", body: JSON.stringify(body) }),
  marketplaces: () => json<{ marketplaces: Marketplace[] }>("/api/v1/settings/marketplaces"),
  addMarketplace: (source: string) =>
    json<{ marketplaces: Marketplace[] }>("/api/v1/settings/marketplaces", { method: "POST", body: JSON.stringify({ source }) }),
  refreshMarketplace: (name: string) =>
    json<{ marketplaces: Marketplace[] }>(`/api/v1/settings/marketplaces/${encodeURIComponent(name)}/refresh`, { method: "POST" }),
  removeMarketplace: (name: string) =>
    json<{ marketplaces: Marketplace[] }>(`/api/v1/settings/marketplaces/${encodeURIComponent(name)}`, { method: "DELETE" }),
  updatePlugin: (name: string, agreed: string[]) =>
    json<PluginOutcome>(`/api/v1/settings/plugins/${encodeURIComponent(name)}/update`, { method: "POST", body: JSON.stringify({ agreed }) }),
  setPluginEnabled: (name: string, enabled: boolean) =>
    json<{ plugins: PluginRow[] }>(`/api/v1/settings/plugins/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ enabled }) }),
  removePlugin: (name: string) =>
    json<{ plugins: PluginRow[] }>(`/api/v1/settings/plugins/${encodeURIComponent(name)}`, { method: "DELETE" }),
  mcpConfig: (projectId: string | null) => json<McpConfigView>(`${settingsPath(projectId)}/mcp`),
  saveMcpServer: (projectId: string | null, name: string, body: McpServerForm) => json<McpConfigView>(`${settingsPath(projectId)}/mcp/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify(body) }),
  setMcpServerEnabled: (projectId: string | null, scope: SettingScope, name: string, enabled: boolean) =>
    json<McpConfigView>(
      `${settingsPath(projectId)}/mcp/${encodeURIComponent(scope)}/${encodeURIComponent(name)}/enabled`,
      { method: "PUT", body: JSON.stringify({ enabled }) },
    ),
  approveMcpServer: (projectId: string | null, name: string, approved: boolean) => json<McpConfigView>(
    `${settingsPath(projectId)}/mcp/${encodeURIComponent(name)}/trust`,
    { method: "PUT", body: JSON.stringify({ approved }) },
  ),
  checkMcp: (projectId: string | null, scope: SettingScope, name: string, authenticate: boolean) =>
    json<{ status: string; tool_count: number; log: string[]; error?: string | null }>(
      `${settingsPath(projectId)}/mcp/${scope}/${encodeURIComponent(name)}/check?authenticate=${authenticate}`,
      { method: "POST" },
    ),
  removeMcpServer: (projectId: string | null, scope: SettingScope, name: string) => json<McpConfigView>(`${settingsPath(projectId)}/mcp/${encodeURIComponent(scope)}/${encodeURIComponent(name)}`, { method: "DELETE" }),
  hooks: () => json<HooksView>("/api/v1/settings/hooks"),
  openHooksFile: () => json<{ opened: "file" }>("/api/v1/settings/hooks/open", { method: "POST" }),
  projectHooks: (projectId: string | null) => json<ProjectHooksView>(`${settingsPath(projectId)}/hooks/project`),
  approveProjectHooks: (projectId: string | null, approved: boolean) => json<ProjectHooksView>(
    `${settingsPath(projectId)}/hooks/project/trust`, { method: "PUT", body: JSON.stringify({ approved }) },
  ),
  worktreeSetup: (projectId: string) => json<WorktreeSetupView>(`${settingsPath(projectId)}/worktrees`),
  saveWorktreeSetup: (projectId: string, commands: string[], patterns: string[]) => json<WorktreeSetupView>(
    `${settingsPath(projectId)}/worktrees`, { method: "PUT", body: JSON.stringify({ commands, patterns }) },
  ),
  trustWorktreeSetup: (projectId: string, approved: boolean) => json<WorktreeSetupView>(
    `${settingsPath(projectId)}/worktrees/trust`, { method: "PUT", body: JSON.stringify({ approved }) },
  ),
  hookRuns: (projectId: string | null) => json<{ runs: HookRun[] }>(`${settingsPath(projectId)}/hooks/runs`),
  sessions: (allProjects = false, archived = false) => json<SessionSummary[]>(
    `/api/v1/sessions?all_projects=${allProjects}${archived ? "&archived=true" : ""}`,
  ),
  snapshot: (id: string) => json<Snapshot>(`/api/v1/sessions/${id}/snapshot`),
  /** What the panels beside the conversation show; without the conversation, which grows with the session. */
  sessionPanels: (id: string) => json<SessionPanels>(`/api/v1/sessions/${id}/snapshot?transcript=false`),
  contextDetail: (id: string, query: ContextDetailQuery) => json<ContextDetail>(`/api/v1/sessions/${id}/context/detail?${"category" in query ? `category=${encodeURIComponent(query.category)}` : `turn=${query.turn}`}`),
  create: (body: Record<string, unknown>) => json<Snapshot & { submit_error?: string }>("/api/v1/sessions", { method: "POST", body: JSON.stringify(body) }),
  preview: (id: string, projectId?: string) => json<Snapshot>(`/api/v1/sessions/${id}/preview${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`),
  submitTurn: (id: string, body: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/sessions/${id}/turns`, { method: "POST", body: JSON.stringify(body) }),
  references: (projectId: string, q: string) => json<{ results: Array<Record<string, unknown>> }>(`/api/v1/workspaces/${projectId}/references?q=${encodeURIComponent(q)}`),
  close: (id: string) => json(`/api/v1/sessions/${id}/close`, { method: "POST", body: "{}" }),
  archive: (id: string, projectId?: string) => json(`/api/v1/sessions/${id}/archive${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`, { method: "POST", body: "{}" }),
  unarchive: (id: string, projectId?: string) => json(`/api/v1/sessions/${id}/unarchive${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`, { method: "POST", body: "{}" }),
  deleteSession: (id: string, projectId?: string) => json(`/api/v1/sessions/${id}${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`, { method: "DELETE" }),
  relabel: (id: string, label: string, projectId?: string) => json(`/api/v1/sessions/${id}/label${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`, { method: "POST", body: JSON.stringify({ label }) }),
  rewindFiles: (id: string, messageId: string) => json<RewindFiles>(
    `/api/v1/sessions/${id}/rewind/files?message_id=${encodeURIComponent(messageId)}`,
  ),
  rewind: (id: string, body: { message_id: string; command_id: string; prompt?: string; files_revision?: string }) => json<Record<string, unknown>>(`/api/v1/sessions/${id}/rewind`, { method: "POST", body: JSON.stringify(body) }),
  fork: (id: string, messageId?: string) => json<Snapshot>(`/api/v1/sessions/${id}/fork`, { method: "POST", body: JSON.stringify(messageId ? { message_id: messageId } : {}) }),
  moveSession: (id: string, environment: "local" | "worktree", carry: boolean) => json<Snapshot>(
    `/api/v1/sessions/${id}/move`, { method: "POST", body: JSON.stringify({ environment, carry }) },
  ),
  setEffort: (id: string, effort: ReasoningEffort) => json<SessionSummary>(`/api/v1/sessions/${id}/effort`, { method: "POST", body: JSON.stringify({ effort }) }),
  setModel: (id: string, model: string) => json<SessionSummary>(`/api/v1/sessions/${id}/model`, { method: "POST", body: JSON.stringify({ model }) }),
  commandStatus: (id: string, commandId: string) => json<{ command_id: string; status: string }>(`/api/v1/sessions/${id}/commands/${commandId}`),
  uploadAttachment: async (id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    const response = await transport().request(`/api/v1/sessions/${id}/attachments`, { method: "POST", credentials: "same-origin", body });
    if (!response.ok) throw new Error((await readFailure(response)).message);
    return response.json();
  },
  deleteAttachment: (id: string, attachmentId: string) => json(`/api/v1/sessions/${id}/attachments/${attachmentId}`, { method: "DELETE" }),
  attachmentUrl: (id: string, attachmentId: string) => `/api/v1/sessions/${id}/attachments/${attachmentId}`,
  attachmentThumbnailUrl: (id: string, attachmentId: string) => `/api/v1/sessions/${id}/attachments/${attachmentId}/thumbnail`,
  artifactUrl: (id: string, artifactId: string) => `/api/v1/sessions/${id}/artifacts/${artifactId}`,
  changes: (id: string, scope: GitChangeScope = "working", patches = false) =>
    json<ChangesSummary>(`/api/v1/sessions/${id}/changes${scope === "working" ? "" : `?scope=${scope}`}${patches ? "&patches=true" : ""}`),
  /** Opens a project file in the person's code editor, on the computer that runs Wright. */
  openFile: (id: string, path: string, line?: number, projectId?: string | null, editor?: string) =>
    json<{ opened: boolean; editor?: string | null }>(`/api/v1/sessions/${id}/file/open`,
      { method: "POST", body: JSON.stringify({ path, line, project_id: projectId, editor }) }),
  patch: (id: string, path: string, scope: GitChangeScope = "working") => json<ChangePatch>(`/api/v1/sessions/${id}/changes/${path.split("/").map(encodeURIComponent).join("/")}${scope === "working" ? "" : `?scope=${scope}`}`),
  changeAction: (id: string, body: { action: ChangeAction; scope: GitChangeScope; paths: string[]; expected_revision: string; hunk?: number; message?: string; confirm?: boolean }) => json<ChangeActionResult>(`/api/v1/sessions/${id}/changes/actions`, { method: "POST", body: JSON.stringify(body) }),
  workspaces: () => json<{ selected_project_id: string | null; projects: Array<{ project_id: string; name: string; root: string; selected?: boolean; exists?: boolean }> }>("/api/v1/workspaces"),
  folders: (path?: string) => json<FolderListing>(`/api/v1/folders${path ? `?path=${encodeURIComponent(path)}` : ""}`),
  cloneWorkspace: (url: string, parent: string) => json<Record<string, unknown>>("/api/v1/workspaces/clone", {
    method: "POST", body: JSON.stringify({ url, parent }),
  }),
  registerWorkspace: (path: string) => json<Record<string, unknown>>("/api/v1/workspaces", { method: "POST", body: JSON.stringify({ path }) }),
  selectWorkspace: (projectId: string) => json<Record<string, unknown>>("/api/v1/workspaces/select", { method: "POST", body: JSON.stringify({ project_id: projectId }) }),
  unregisterWorkspace: (projectId: string) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}`, { method: "DELETE" }),
  /** Branch and uncommitted-file count of a session's own directory; never opens the session. */
  sessionGit: (sessionId: string, projectId?: string) => json<GitStatus>(sessionRead(sessionId, "git", projectId)),
  workspaceGit: (projectId: string) => json<GitStatus>(`/api/v1/workspaces/${projectId}/git`),
  /** Read-only git status of a registered project, for sessions whose runtime is not running. */
  workspaceChanges: (projectId: string) => json<ChangesSummary>(`/api/v1/workspaces/${projectId}/changes`),
  workspaceTree: (projectId: string, path = "") => json<{ path: string; entries: Array<{ name: string; path: string; kind: string; size: number | null; ignored?: boolean }> }>(`/api/v1/workspaces/${projectId}/tree?path=${encodeURIComponent(path)}`),
  workspaceFile: (projectId: string, path: string) => json<{ path: string; content: string; binary: boolean; line_count?: number }>(`/api/v1/workspaces/${projectId}/file?path=${encodeURIComponent(path)}`),
  workspaceSessions: (projectId: string) => json<SessionSummary[]>(`/api/v1/workspaces/${projectId}/sessions`),
  createInWorkspace: (projectId: string, body: Record<string, unknown>) => json<Snapshot>(`/api/v1/workspaces/${projectId}/sessions`, { method: "POST", body: JSON.stringify(body) }),
  commands: () => json<Array<{ name: string; description: string; usage: string }>>("/api/v1/commands"),
  search: (sessionId: string, q: string, kind: string, projectId?: string) => json<{
    kind: string; results: Array<Record<string, unknown>>;
  }>(sessionRead(sessionId, `search?q=${encodeURIComponent(q)}&kind=${encodeURIComponent(kind)}`, projectId)),
  resolveFiles: (sessionId: string, candidates: string[], contextPaths: string[], projectId?: string) => json<{
    resolved: Record<string, string | null>;
  }>(sessionRead(sessionId, "resolve-files", projectId), {
    method: "POST",
    body: JSON.stringify({ candidates, context_paths: contextPaths }),
  }),
  tree: (sessionId: string, path = "", projectId?: string) => json<{
    path: string; entries: Array<{ name: string; path: string; kind: string; size: number | null; ignored?: boolean }>;
  }>(sessionRead(sessionId, `tree?path=${encodeURIComponent(path)}`, projectId)),
  pictureUrl: (sessionId: string, path: string, projectId?: string) => sessionRead(sessionId, `picture?path=${encodeURIComponent(path)}`, projectId),
  file: (sessionId: string, path: string, projectId?: string, known = "") => json<{
    path: string; content: string; binary: boolean; line_count?: number;
    version?: string; unchanged?: boolean; truncated?: boolean; size?: number;
  }>(sessionRead(sessionId, `file?path=${encodeURIComponent(path)}${known && `&known=${encodeURIComponent(known)}`}`, projectId)),
  workspaceInfo: (sessionId: string) => json<Record<string, unknown>>(`/api/v1/sessions/${sessionId}/workspace`),
  policy: (sessionId: string, body: { interaction_mode?: string; permission_mode?: string; execution_mode?: ExecutionMode }) => json<Record<string, unknown>>(`/api/v1/sessions/${sessionId}/policy`, { method: "POST", body: JSON.stringify(body) }),
  /** Leaves Plan mode and sends `prompt`, the go-ahead for the plan. */
  startPlan: (sessionId: string, prompt: string, permissionMode?: string) => json<Record<string, unknown>>(
    `/api/v1/sessions/${sessionId}/plan/start`, {
      method: "POST",
      body: JSON.stringify({ prompt, command_id: crypto.randomUUID(), permission_mode: permissionMode }),
    }),
  /** Only called for servers the snapshot marks `toggleable`. */
  contextRequest: (sessionId: string, raw = false) => json<ContextRequest>(`/api/v1/sessions/${sessionId}/context/request${raw ? "?raw=true" : ""}`),
  turnRequests: (sessionId: string, ordinal: number) => json<{ requests: string[] }>(`/api/v1/sessions/${sessionId}/turns/${ordinal}/requests`),
  subagentTimeline: (sessionId: string, taskId: string, projectId?: string) => json<SubagentTimeline>(
    sessionRead(sessionId, `agents/${encodeURIComponent(taskId)}/timeline`, projectId)),
  cancelSubagent: (sessionId: string, taskId: string) => json<{ task_id: string; status: string }>(
    `/api/v1/sessions/${sessionId}/agents/${encodeURIComponent(taskId)}/cancel`, { method: "POST" }),
  messageSubagent: (sessionId: string, taskId: string, text: string) => json<{ task_id: string; status: string }>(
    `/api/v1/sessions/${sessionId}/agents/${encodeURIComponent(taskId)}/message`,
    { method: "POST", body: JSON.stringify({ text }) }),
  mergeSubagent: (sessionId: string, taskId: string) => json<SubagentMerge>(
    `/api/v1/sessions/${sessionId}/agents/${encodeURIComponent(taskId)}/merge`, { method: "POST" }),
  changeGoal: (sessionId: string, action: GoalAction) => json<{ goal: SessionGoal | null }>(
    `/api/v1/sessions/${sessionId}/goal/${action}`, { method: "POST" }),
  stopBackground: (sessionId: string, taskId: string) => json<{ stopped: boolean }>(
    `/api/v1/sessions/${sessionId}/background/${encodeURIComponent(taskId)}/stop`, { method: "POST" }),
  recordedRequest: (sessionId: string, requestId: string) => json<RecordedRequest>(`/api/v1/sessions/${sessionId}/requests/${encodeURIComponent(requestId)}`),
  skills: (sessionId: string) => json<{ skills: SkillView[] }>(`/api/v1/sessions/${sessionId}/skills`),
  setSkill: (sessionId: string, skillId: string, enabled: boolean) => json<{ skills: SkillView[] }>(`/api/v1/sessions/${sessionId}/skills/${encodeURIComponent(skillId)}`, { method: "POST", body: JSON.stringify({ enabled }) }),
  /** The side conversations of a session in which something was asked. */
  sides: (sessionId: string) => json<{ sides: SideSummary[] }>(`/api/v1/sessions/${sessionId}/sides`),
  /** Opens one, or starts it under the id given here. */
  openSide: (sessionId: string, sideId: string) => json<{ session_id: string }>(
    `/api/v1/sessions/${sessionId}/sides/${sideId}`, { method: "POST" }),
  /** Its tab was closed: it is kept, unless nothing was asked in it. */
  leaveSide: (sessionId: string, sideId: string) => json<{ left: boolean }>(
    `/api/v1/sessions/${sessionId}/sides/${sideId}/leave`, { method: "POST" }),
  deleteSide: (sessionId: string, sideId: string) => json<{ deleted: boolean }>(
    `/api/v1/sessions/${sessionId}/sides/${sideId}`, { method: "DELETE" }),
  setMcpServer: (sessionId: string, name: string, enabled: boolean) => json<Record<string, unknown>>(`/api/v1/sessions/${sessionId}/mcp/${encodeURIComponent(name)}`, { method: "POST", body: JSON.stringify({ enabled }) }),
  trustMcpServer: (sessionId: string, name: string, approved: boolean) => json<Record<string, unknown>>(
    `/api/v1/sessions/${sessionId}/mcp/${encodeURIComponent(name)}/trust`,
    { method: "POST", body: JSON.stringify({ approved }) },
  ),
  trustProjectHooks: (sessionId: string, approved: boolean) => json<{ project_hooks: ProjectHooksView }>(
    `/api/v1/sessions/${sessionId}/hooks/trust`, { method: "POST", body: JSON.stringify({ approved }) },
  ),
  reconnectMcpServer: (sessionId: string, name: string) => json<Record<string, unknown>>(
    `/api/v1/sessions/${sessionId}/mcp/${encodeURIComponent(name)}/reconnect`, { method: "POST" },
  ),
  grants: (sessionId: string) => json<Grants>(`/api/v1/sessions/${sessionId}/grants`),
  revokeGrant: (sessionId: string, ruleId: string, source: string, expected_version: string) => json<Grants>(`/api/v1/sessions/${sessionId}/grants/${ruleId}/revoke`, { method: "POST", body: JSON.stringify({ source, expected_version }) }),
  addGrant: (sessionId: string, resource: Record<string, unknown>, lifetime: string, expected_version: string) => json<Grants>(`/api/v1/sessions/${sessionId}/grants`, { method: "POST", body: JSON.stringify({ resource, lifetime, expected_version }) }),
  moveGrant: (sessionId: string, id: string, action: "promote" | "undo-promotion", expected_version: string) =>
    json<Grants & { promotion?: string }>(`/api/v1/sessions/${sessionId}/grants/${encodeURIComponent(id)}/${action}`, {
      method: "POST", body: JSON.stringify({ expected_version, confirm: true }),
    }),
  sandbox: (sessionId: string, action: "setup" | "cleanup") => json<SandboxStatus>(`/api/v1/sessions/${sessionId}/sandbox`, { method: "POST", body: JSON.stringify({ action }) }),
  review: (sessionId: string, { scope, patches }: { scope: "session" | "turn"; patches: boolean }) =>
    json<ReviewSummary>(`/api/v1/sessions/${sessionId}/review?scope=${scope}&patches=${patches}`),
  reviewPatch: (sessionId: string, path: string, scope: "session" | "turn" = "session") =>
    json<ChangePatch>(`/api/v1/sessions/${sessionId}/review/patch?path=${encodeURIComponent(path)}&scope=${scope}`),
  reviewAction: (sessionId: string, action: "accept" | "revert", paths: string[], expectedRevision?: string) => json<ChangeActionResult>(`/api/v1/sessions/${sessionId}/review/${action}`, { method: "POST", body: JSON.stringify({ confirm: true, paths, expected_revision: expectedRevision }) }),
  memory: (projectId: string) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory`),
  memoryItemChanges: (projectId: string, itemId: string) => json<unknown>(`/api/v1/workspaces/${projectId}/memory/items/${itemId}/changes`),
  createFact: (projectId: string, body: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/facts`, { method: "POST", body: JSON.stringify(body) }),
  updateFact: (projectId: string, factId: string, body: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/facts/${factId}`, { method: "PATCH", body: JSON.stringify(body) }),
  confirmFact: (projectId: string, factId: string) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/facts/${factId}/confirm`, { method: "POST" }),
  forgetMemory: (projectId: string, itemId: string) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/items/${itemId}`, { method: "DELETE", body: JSON.stringify({ confirm: true }) }),
  createCommitment: (projectId: string, body: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/commitments`, { method: "POST", body: JSON.stringify(body) }),
  updateCommitment: (projectId: string, commitmentId: string, body: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/commitments/${commitmentId}`, { method: "PATCH", body: JSON.stringify(body) }),
  revertMemoryChange: (projectId: string, changeId: number) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/memory/changes/${changeId}/revert`, { method: "POST" }),
  workspaceSearch: (projectId: string, q: string, kind: string) => json<{ kind: string; results: Array<Record<string, unknown>> }>(`/api/v1/workspaces/${projectId}/search?q=${encodeURIComponent(q)}&kind=${encodeURIComponent(kind)}`),
  skillFiles: (projectId: string) => json<{ skills: SkillFileRow[]; errors: string[] }>(`/api/v1/workspaces/${projectId}/skills`),
  skillFile: (projectId: string, id: string, scope: string) => json<SkillFileView>(
    `/api/v1/workspaces/${projectId}/skills/${encodeURIComponent(id)}?scope=${scope}`),
  /** `text` is the whole file; a new skill may give `description` and `body` instead, and no `expected_revision`. */
  saveSkillFile: (projectId: string, id: string, body: {
    scope: string; description?: string; body?: string; text?: string; expected_revision?: string;
  }) => json<SkillFileView>(`/api/v1/workspaces/${projectId}/skills/${encodeURIComponent(id)}`, {
    method: "PUT", body: JSON.stringify(body),
  }),
  deleteSkillFile: (projectId: string, skillId: string, scope: string) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/skills/${encodeURIComponent(skillId)}`, { method: "DELETE", body: JSON.stringify({ confirm: true, scope }) }),
  /** Whether a page of this machine answers and lets itself be shown in the console. */
  localPage: (url: string) => json<{ state: "ok" | "unreachable" | "refused"; frame?: string | null }>(`/api/v1/local-page?url=${encodeURIComponent(url)}`),
  terminals: (projectId: string) => json<UserTerminalsView>(`/api/v1/workspaces/${projectId}/terminals`),
  openTerminal: (projectId: string, size: { cols: number; rows: number }) => json<UserTerminal>(`/api/v1/workspaces/${projectId}/terminals`, { method: "POST", body: JSON.stringify(size) }),
  renameTerminal: (terminalId: string, title: string) => json<UserTerminal>(`/api/v1/terminals/${encodeURIComponent(terminalId)}`, { method: "PATCH", body: JSON.stringify({ title }) }),
  closeTerminal: (terminalId: string) => json<{ closed: boolean }>(`/api/v1/terminals/${encodeURIComponent(terminalId)}`, { method: "DELETE" }),
  terminalStreamUrl: (terminalId: string) => `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/v1/terminals/${encodeURIComponent(terminalId)}/stream`,
  projectSchedules: (projectId: string) => json<Array<Record<string, unknown>>>(`/api/v1/workspaces/${projectId}/schedules`),
  createSchedule: (projectId: string, body: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/schedules`, { method: "POST", body: JSON.stringify(body) }),
  scheduleAction: (projectId: string, scheduleId: string, action: string, body: Record<string, unknown> = {}) => json<Record<string, unknown>>(`/api/v1/workspaces/${projectId}/schedules/${scheduleId}/${action}`, { method: "POST", body: JSON.stringify(body) }),
  openRun: (projectId: string, runId: string) => json<{ session_id: string }>(`/api/v1/workspaces/${projectId}/runs/${runId}/open`, { method: "POST" }),
  scheduleRuns: (projectId: string, scheduleId: string) => json<Array<Record<string, unknown>>>(`/api/v1/workspaces/${projectId}/schedules/${scheduleId}/runs`),
  uploadDocument: async (id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    const response = await transport().request(`/api/v1/sessions/${id}/documents`, { method: "POST", credentials: "same-origin", body });
    if (!response.ok) throw new Error((await readFailure(response)).message);
    return response.json() as Promise<{ id: string; filename: string }>;
  },
};
