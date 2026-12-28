import { useCallback, useRef, useState } from "react";
import { api } from "../api";

export type WorkspaceRow = { project_id: string; name: string; root: string; selected?: boolean; exists?: boolean };
type Registry = Awaited<ReturnType<typeof api.workspaces>>;

/**
 * Registered projects and which one the console is working in. The launch
 * project is the one the server started in; its sessions may be listed
 * without a project id.
 */
export function useWorkspaces(onError: (message: string) => void) {
  const [workspaces, setWorkspaces] = useState<WorkspaceRow[]>([]);
  const workspaceId = useRef<string | null>(null);
  const launchId = useRef<string | null>(null);
  const launchRoot = useRef<string | undefined>(undefined);
  const selection = useRef<Promise<unknown>>(Promise.resolve());
  const onErrorRef = useRef(onError);
  onErrorRef.current = onError;

  /** The project new work belongs to: the selected one, else the launch project. */
  const projectKey = useCallback(() => String(workspaceId.current || launchId.current || ""), []);

  const setLaunchProject = useCallback((project: Record<string, unknown>) => {
    launchId.current = String(project.project_id ?? "");
    launchRoot.current = typeof project.project_root === "string" ? project.project_root : undefined;
  }, []);

  /** Shows the registry as the server reports it, including its selection. */
  const applyRegistry = useCallback((registry: Registry) => {
    setWorkspaces(registry.projects.map((item) => ({
      ...item, selected: item.project_id === registry.selected_project_id,
    })));
    workspaceId.current = registry.selected_project_id;
  }, []);

  /** Switches project here at once and saves the choice in order, so a slow save never wins over a later one. */
  const selectWorkspace = useCallback((projectId: string) => {
    workspaceId.current = projectId;
    setWorkspaces((items) => items.map((item) => ({ ...item, selected: item.project_id === projectId })));
    selection.current = selection.current.catch(() => undefined)
      .then(() => api.selectWorkspace(projectId));
    selection.current.catch((error) => { if (workspaceId.current === projectId) onErrorRef.current(String(error)); });
  }, []);

  /** Adds a folder, or with `cloneFrom` the repository that is fetched into it. */
  const registerWorkspace = useCallback(async (path: string, cloneFrom?: string) => {
    if (cloneFrom) await api.cloneWorkspace(cloneFrom, path);
    else await api.registerWorkspace(path);
    const registry = await api.workspaces();
    setWorkspaces(registry.projects.map((item) => ({ ...item, selected: item.project_id === workspaceId.current })));
  }, []);

  const unregisterWorkspace = useCallback(async (projectId: string) => {
    await api.unregisterWorkspace(projectId);
    applyRegistry(await api.workspaces());
  }, [applyRegistry]);

  return {
    workspaces, workspaceId, launchId, launchRoot, projectKey,
    setLaunchProject, applyRegistry, selectWorkspace, registerWorkspace, unregisterWorkspace,
  };
}
