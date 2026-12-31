import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import type {
  BackgroundView, RemoteView,
  HookRun, HooksView, McpConfigView, McpServerForm, PermissionDefaultsView, PluginRow, ProjectHooksView, SecretPlace,
  SettingScope, SkillFileRow,
  SkillSwitchesView, UserBrowserView,
} from "../../../types";
import type { Run } from "./useRuntimeSettings";

/** One server resource: loaded on mount and when `key` changes, replaced by each edit's response. */
export type Resource<T> = {
  data: T | null;
  error: string;
  apply: (edit: () => Promise<T>) => Promise<boolean>;
  reload: () => void;
  /** Loads again and says when that is done: the failure, or an empty string. */
  refetch: () => Promise<string>;
};

export function messageOf(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function useResource<T>(load: () => Promise<T>, key: string, run: Run): Resource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const generation = useRef(0);
  // `load` is rebuilt every render; `key` names what it reads.
  const loader = useRef(load);
  loader.current = load;
  const refetch = useCallback(async () => {
    const request = ++generation.current;
    try {
      const next = await loader.current();
      if (request === generation.current) { setData(next); setError(""); }
      return "";
    } catch (reason) {
      const failure = messageOf(reason);
      if (request === generation.current) setError(failure);
      return failure;
    }
  }, []);
  useEffect(() => { void refetch(); }, [key, refetch]);
  const apply = async (edit: () => Promise<T>) => {
    const request = ++generation.current;
    const next = await run(edit);
    if (next === undefined) return false;
    if (request === generation.current) setData(next);
    return true;
  };
  const reload = useCallback(() => { void refetch(); }, [refetch]);
  return { data, error, apply, reload, refetch };
}

/** Read a resource again when a setting it depends on was changed. */
export function useReloadOnChange(value: unknown, reload: () => void) {
  const previous = useRef<unknown>(undefined);
  useEffect(() => {
    if (previous.current !== undefined && previous.current !== value) reload();
    previous.current = value;
  }, [value, reload]);
}

export function useSecrets(run: Run) {
  const resource = useResource(() => api.secrets(), "secrets", run);
  return {
    ...resource,
    set: (name: string, value: string | null) => resource.apply(() => api.setSecret(name, value)),
    move: (to: SecretPlace) => resource.apply(() => api.moveSecrets(to)),
  };
}
export type SecretsState = ReturnType<typeof useSecrets>;

export function usePermissionDefaults(
  projectId: string | null, run: Run, onDefault?: (mode: string) => void,
) {
  const resourceState = useResource<PermissionDefaultsView>(() => api.permissionDefaults(projectId), `permissions:${projectId}`, run);
  return {
    ...resourceState,
    setMode: (mode: string) => resourceState.apply(async () => {
      const next = await api.setPermissionMode(projectId, mode);
      onDefault?.(next.mode);
      return next;
    }),
    setReadOnlyCommands: (enabled: boolean) => resourceState.apply(() => api.setReadOnlyCommands(projectId, enabled)),
    addRule: (body: { effect: "deny" | "ask"; scope: SettingScope; text: string }) => resourceState.apply(() => api.addPermissionRule(projectId, body)),
    addAllow: (scope: SettingScope, resource: Record<string, unknown>) =>
      resourceState.apply(() => api.addPermissionAllow(projectId, scope, resource)),
    removeRule: (scope: string, id: string) =>
      resourceState.apply(() => api.removePermissionRule(projectId, scope, id)),
  };
}
export type PermissionDefaultsState = ReturnType<typeof usePermissionDefaults>;

export function useSkillSwitches(projectId: string | null, run: Run) {
  const resource = useResource<SkillSwitchesView>(() => api.skillSwitches(projectId), `skills:${projectId}`, run);
  return {
    ...resource,
    /** ``here`` turns it off in this project only. */
    toggle: (id: string, enabled: boolean, here = false) =>
      resource.apply(() => api.setSkillSwitch(projectId, id, enabled, here)),
  };
}
export type SkillSwitchesState = ReturnType<typeof useSkillSwitches>;

const NO_SKILL_FILES: { skills: SkillFileRow[]; errors: string[] } = { skills: [], errors: [] };

export function useSkillFiles(projectId: string | null, run: Run) {
  return useResource(async () => projectId ? api.skillFiles(projectId) : NO_SKILL_FILES, `skill-files:${projectId}`, run);
}
export type SkillFilesState = ReturnType<typeof useSkillFiles>;

export function usePlugins(run: Run) {
  const resource = useResource<{ plugins: PluginRow[] }>(() => api.plugins(), "plugins", run);
  return {
    ...resource,
    toggle: (name: string, enabled: boolean) => resource.apply(() => api.setPluginEnabled(name, enabled)),
    remove: (name: string) => resource.apply(() => api.removePlugin(name)),
  };
}
export type PluginsState = ReturnType<typeof usePlugins>;

export function useBackground(run: Run) {
  const resource = useResource<BackgroundView>(() => api.background(), "background", run);
  return {
    ...resource,
    change: (body: { running?: boolean; at_login?: boolean }) => resource.apply(() => api.changeBackground(body)),
  };
}

export function useRemote(run: Run) {
  const resource = useResource<RemoteView>(() => api.remote(), "remote", run);
  return {
    ...resource,
    change: (body: Parameters<typeof api.changeRemote>[0]) => resource.apply(() => api.changeRemote(body)),
    remove: (id: string) => resource.apply(() => api.removePhone(id)),
  };
}

export function useUserBrowser(run: Run) {
  const resource = useResource<UserBrowserView>(() => api.userBrowser(), "user-browser", run);
  return {
    ...resource,
    setUp: () => resource.apply(() => api.setUpUserBrowser()),
    remove: () => resource.apply(() => api.removeUserBrowser()),
  };
}

export function useMcpConfig(projectId: string | null, run: Run) {
  const resource = useResource<McpConfigView>(() => api.mcpConfig(projectId), `mcp:${projectId}`, run);
  return {
    ...resource,
    save: (name: string, form: McpServerForm) => resource.apply(() => api.saveMcpServer(projectId, name, form)),
    setEnabled: (scope: SettingScope, name: string, enabled: boolean) =>
      resource.apply(() => api.setMcpServerEnabled(projectId, scope, name, enabled)),
    check: (scope: SettingScope, name: string, authenticate: boolean) =>
      api.checkMcp(projectId, scope, name, authenticate),
    approve: (name: string, approved: boolean) => resource.apply(() => api.approveMcpServer(projectId, name, approved)),
    remove: (scope: SettingScope, name: string) => resource.apply(() => api.removeMcpServer(projectId, scope, name)),
  };
}
export type McpConfigState = ReturnType<typeof useMcpConfig>;

const NO_HOOKS: ProjectHooksView = { status: "none", files: [], hooks: [], problems: [] };

/** `path` is the saved setting: choosing another file reads that one. */
export function useHooks(projectId: string | null, path: string, run: Run) {
  const file = useResource<HooksView>(() => api.hooks(), `hooks:${path}`, run);
  const runs = useResource<{ runs: HookRun[] }>(() => api.hookRuns(projectId), `hook-runs:${projectId}`, run);
  const project = useResource<ProjectHooksView>(
    async () => projectId ? api.projectHooks(projectId) : NO_HOOKS, `project-hooks:${projectId}`, run,
  );
  return {
    ...file, runs, project,
    approveProject: (approved: boolean) => project.apply(() => api.approveProjectHooks(projectId, approved)),
  };
}
export type HooksState = ReturnType<typeof useHooks>;
