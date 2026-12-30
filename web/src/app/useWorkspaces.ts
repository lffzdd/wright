import { useCallback, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { confirmDialog } from "../components/ui/dialogs";
import { useT } from "../i18n";

export type WorkspaceRow = { project_id: string; name: string; root: string; selected?: boolean; exists?: boolean;
  /** The place for conversations without a folder. */
  chat?: boolean };
type Registry = Awaited<ReturnType<typeof api.workspaces>>;

/**
 * Registered projects and which one the console is working in. The launch
 * project is the one the server started in; its sessions may be listed
 * without a project id.
 */
export function useWorkspaces(onError: (message: string) => void) {
  const tr = useT();
  const [listed, setWorkspaces] = useState<WorkspaceRow[]>([]);
  const workspaces = useMemo(() => listed.map((row) => (
    row.chat ? { ...row, name: tr("web.folder.none"), root: "" } : row)), [listed, tr]);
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

  /** Reads the projects again; the one in use stays. */
  const reload = useCallback(async () => {
    const registry = await api.workspaces();
    setWorkspaces(registry.projects.map((item) => ({ ...item, selected: item.project_id === workspaceId.current })));
  }, []);

  /** Adds a folder, or with `cloneFrom` the repository that is fetched into it. */
  const registerWorkspace = useCallback(async (path: string, cloneFrom?: string) => {
    const added = cloneFrom ? await api.cloneWorkspace(cloneFrom, path) : await api.registerWorkspace(path);
    await reload();
    return String(added.project_id);
  }, [reload]);

  /** Makes the place for conversations without a folder. */
  const registerChat = useCallback(async () => {
    const { project_id } = await api.registerChat();
    await reload();
    return project_id;
  }, [reload]);

  /** Asks first; false when the person kept it. */
  const unregisterWorkspace = useCallback(async (workspace: Pick<WorkspaceRow, "project_id" | "name">) => {
    const agreed = await confirmDialog({
      title: tr("web.unregister_confirm", { name: workspace.name }), message: tr("web.unregister_help"),
      confirmLabel: tr("web.unregister_workspace"), danger: true,
    });
    if (!agreed) return false;
    await api.unregisterWorkspace(workspace.project_id);
    applyRegistry(await api.workspaces());
    return true;
  }, [applyRegistry, tr]);

  return {
    reload, workspaces, workspaceId, launchId, launchRoot, projectKey,
    setLaunchProject, applyRegistry, selectWorkspace, registerWorkspace, registerChat, unregisterWorkspace,
  };
}
