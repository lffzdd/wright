import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import type { ViewState } from "../../types";
import type { FileResolverMeta } from "./openFile";

const BATCH_DELAY_MS = 16;

/**
 * Batches candidate file paths discovered in Markdown chunks into a single
 * server-side `/resolve-files` request per tick, using the session's accessed
 * paths (files and listed directories) for context-aware disambiguation.
 */
export function useFileResolver(
  sessionId: string | undefined,
  accessedPaths: readonly string[],
  projectId?: string,
): FileResolverMeta {
  const contextKey = accessedPaths.join("\0");
  const contextRef = useRef<readonly string[]>(accessedPaths);
  contextRef.current = accessedPaths;

  const [resolvedMap, setResolvedMap] = useState<Record<string, string | null>>({});
  const resolvedRef = useRef<Record<string, string | null>>({});
  const pendingRef = useRef<Set<string>>(new Set());
  const inflightRef = useRef<Set<string>>(new Set());
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const epochRef = useRef(0);

  useEffect(() => {
    epochRef.current += 1;
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    pendingRef.current.clear();
    inflightRef.current.clear();
    resolvedRef.current = {};
    setResolvedMap({});
  }, [sessionId, projectId, contextKey]);

  const flush = useCallback(() => {
    timerRef.current = null;
    if (!sessionId || pendingRef.current.size === 0) return;

    const batch = [...pendingRef.current];
    pendingRef.current.clear();
    for (const item of batch) inflightRef.current.add(item);

    const requestEpoch = epochRef.current;
    api.resolveFiles(sessionId, batch, [...contextRef.current], projectId)
      .then((response) => {
        for (const item of batch) inflightRef.current.delete(item);
        if (epochRef.current !== requestEpoch) return;
        const incoming = response?.resolved;
        if (!incoming || typeof incoming !== "object") return;
        const next = { ...resolvedRef.current, ...incoming };
        resolvedRef.current = next;
        setResolvedMap(next);
      })
      .catch(() => {
        for (const item of batch) inflightRef.current.delete(item);
      });
  }, [sessionId, projectId]);

  const requestResolve = useCallback((rawPath: string) => {
    if (!sessionId || !rawPath) return;
    if (rawPath in resolvedRef.current || inflightRef.current.has(rawPath)) return;
    pendingRef.current.add(rawPath);
    if (!timerRef.current) {
      timerRef.current = setTimeout(flush, BATCH_DELAY_MS);
    }
  }, [flush, sessionId]);

  const resolve = useCallback(
    (rawPath: string): string | null | undefined => (
      Object.prototype.hasOwnProperty.call(resolvedMap, rawPath) ? resolvedMap[rawPath] : undefined
    ),
    [resolvedMap],
  );

  const pictureUrl = useMemo(
    () => (sessionId ? (path: string) => api.pictureUrl(sessionId, path, projectId) : undefined),
    [sessionId, projectId],
  );

  return useMemo(() => ({ resolve, requestResolve, pictureUrl }), [resolve, requestResolve, pictureUrl]);
}

/** The resolver for text about a session, wherever it shows: the conversation or the side panel. */
export function useSessionFiles(state: ViewState): FileResolverMeta {
  const { session, accessed_files: accessed } = state;
  const paths = useMemo(() => (accessed ?? []).map((item) => item.path), [accessed]);
  return useFileResolver(session.session_id, paths, session.active ? undefined : session.project_id);
}
