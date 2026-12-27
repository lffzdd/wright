import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { isPicture } from "../code/fileRef";
import { normalizeRoot, projectRelative } from "./filesModel";

type HistoryWorkspace = { sessionId: string; root: string; projectId: string };

type SessionFiles = {
  root?: string | null;
  /** Registered project that owns a saved session; unused for a live one. */
  ownerId?: string;
  /** False once a saved session's execution directory is gone. */
  recoverable?: boolean;
};

/**
 * Reads the session's files. Files, tree and search always go through the
 * session, so a saved session reads its own execution directory (including a
 * worktree) without being resumed. Git status for a saved session has no
 * runtime, so it comes from the project's registered workspace, and only when
 * that workspace is the session's own root.
 */
export function useWorkspaceFiles(
  sessionId: string, historyOnly: boolean, { root, ownerId, recoverable }: SessionFiles,
) {
  const tr = useT();
  const [history, setHistory] = useState<HistoryWorkspace | null>(null);
  const historyProjectId = history?.sessionId === sessionId && history.root === root ? history.projectId : null;
  const owner = historyOnly ? ownerId : undefined;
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

  const readTree = useCallback((path: string) => api.tree(sessionId, path, owner), [sessionId, owner]);
  const readFile = useCallback((path: string, known?: string) => {
    const relative = projectRelative(path, root ?? undefined);
    if (relative === null) return Promise.reject(new Error(tr("web.file_outside_workspace")));
    const read = known ? api.file(sessionId, relative, owner, known) : api.file(sessionId, relative, owner);
    return read.then((file) => (
      isPicture(relative) ? { ...file, picture: api.pictureUrl(sessionId, relative, owner) } : file
    ));
  }, [sessionId, owner, root, tr]);
  const searchFiles = useCallback(async (query: string) => {
    const result = await api.search(sessionId, query, "file", owner);
    return result.results.filter((item): item is { path: string } => typeof item.path === "string");
  }, [sessionId, owner]);
  const readChanges = useCallback(() => historyOnly && historyProjectId
    ? api.workspaceChanges(historyProjectId)
    : api.changes(sessionId), [sessionId, historyOnly, historyProjectId]);

  return {
    historyProjectId, canReadFiles: !historyOnly || recoverable !== false, readTree, readFile, searchFiles, readChanges,
  };
}
