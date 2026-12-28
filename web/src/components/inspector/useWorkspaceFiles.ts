import { useCallback } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { isPicture } from "../code/fileRef";
import { projectRelative } from "./filesModel";

type SessionFiles = {
  root?: string | null;
  /** Registered project that owns a saved session; unused for a live one. */
  ownerId?: string;
  /** False once a saved session's execution directory is gone. */
  recoverable?: boolean;
};

/**
 * Reads the session's files, and which of them changed. All of it goes through the session, so a saved
 * session reads its own execution directory (including a worktree) without being resumed.
 */
export function useWorkspaceFiles(
  sessionId: string, historyOnly: boolean, { root, ownerId, recoverable }: SessionFiles,
) {
  const tr = useT();
  const owner = historyOnly ? ownerId : undefined;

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
  const readChanges = useCallback(() => api.changes(sessionId), [sessionId]);

  return { canReadFiles: !historyOnly || recoverable !== false, readTree, readFile, searchFiles, readChanges };
}
