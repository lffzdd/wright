import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { normalizeRoot, projectRelative } from "./filesModel";

type HistoryWorkspace = { sessionId: string; root: string; projectId: string };

/**
 * Reads the session's project files. A live session reads through its runtime;
 * a history session has none, so it reads its project's registered workspace
 * instead, when one still matches its root.
 */
export function useWorkspaceFiles(sessionId: string, historyOnly: boolean, root?: string | null) {
  const tr = useT();
  const [history, setHistory] = useState<HistoryWorkspace | null>(null);
  const historyProjectId = history?.sessionId === sessionId && history.root === root ? history.projectId : null;
  const viaWorkspace = historyOnly && historyProjectId ? historyProjectId : null;
  useEffect(() => {
    let current = true;
    setHistory(null);
    if (historyOnly && root) {
      api.workspaces().then((result) => {
        if (!current) return;
        const project = result.projects
          .find((item) => item.exists !== false && normalizeRoot(item.root) === normalizeRoot(root));
        if (project) setHistory({ sessionId, root, projectId: project.project_id });
      }).catch(() => undefined);
    }
    return () => { current = false; };
  }, [sessionId, historyOnly, root]);

  const readTree = useCallback((path: string) => viaWorkspace
    ? api.workspaceTree(viaWorkspace, path)
    : api.tree(sessionId, path), [sessionId, viaWorkspace]);
  const readFile = useCallback((path: string) => {
    const relative = projectRelative(path, root ?? undefined);
    if (relative === null) return Promise.reject(new Error(tr("web.file_outside_workspace")));
    return viaWorkspace ? api.workspaceFile(viaWorkspace, relative) : api.file(sessionId, relative);
  }, [sessionId, viaWorkspace, root, tr]);
  const searchFiles = useCallback(async (query: string) => {
    const result = viaWorkspace
      ? await api.workspaceSearch(viaWorkspace, query, "file")
      : await api.search(sessionId, query, "file");
    return result.results.filter((item): item is { path: string } => typeof item.path === "string");
  }, [sessionId, viaWorkspace]);
  const readChanges = useCallback(() => viaWorkspace
    ? api.workspaceChanges(viaWorkspace)
    : api.changes(sessionId), [sessionId, viaWorkspace]);

  return {
    historyProjectId, canReadFiles: !historyOnly || !!historyProjectId, readTree, readFile, searchFiles, readChanges,
  };
}
