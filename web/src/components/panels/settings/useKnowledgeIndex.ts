import { useCallback, useEffect, useState } from "react";
import { api } from "../../../api";
import type { KnowledgeSearchView, KnowledgeStatusView } from "../../../types";

/**
 * The knowledge index as the settings page sees it: its status, a rebuild,
 * and a trial search. `refreshKey` reloads the status when the settings change.
 */
export function useKnowledgeIndex(projectId: string | null, refreshKey: string) {
  const [status, setStatus] = useState<KnowledgeStatusView | null>(null);
  const [rebuilding, setRebuilding] = useState(false);
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<KnowledgeSearchView | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api.knowledgeStatus(projectId).then((value) => {
      if (alive) setStatus(value);
    }).catch(() => {
      if (alive) setStatus(null);
    });
    return () => { alive = false; };
  }, [projectId, refreshKey]);

  const rebuild = useCallback(async () => {
    setRebuilding(true);
    setError("");
    try {
      setStatus((await api.knowledgeRebuild(projectId)).status);
    } catch (reason) {
      setError(String(reason instanceof Error ? reason.message : reason));
    } finally {
      setRebuilding(false);
    }
  }, [projectId]);

  const search = useCallback(async (query: string) => {
    if (!query.trim()) return;
    setSearching(true);
    setError("");
    try {
      setResult(await api.knowledgeSearch(projectId, query.trim()));
      // A search may have built or updated the index.
      setStatus(await api.knowledgeStatus(projectId));
    } catch (reason) {
      setError(String(reason instanceof Error ? reason.message : reason));
    } finally {
      setSearching(false);
    }
  }, [projectId]);

  return { status, rebuilding, searching, result, error, rebuild, search };
}
