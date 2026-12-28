import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import type { NamedFile } from "../../../app/droppedFiles";
import type { KnowledgeStatusView, KnowledgeWhere } from "../../../types";
import { messageOf } from "./resources";

const POLL_MS = 1_000;

/**
 * The knowledge base: what is in it, how far indexing is, and changes to it.
 * Indexing starts again when `models` changes.
 */
export function useKnowledge(projectId: string | null, models: string) {
  const [status, setStatus] = useState<KnowledgeStatusView | null>(null);
  const [error, setError] = useState("");
  /** What is being added now. */
  const [adding, setAdding] = useState("");
  const current = useRef(0);

  const apply = useCallback(async (work: () => Promise<KnowledgeStatusView>) => {
    const request = ++current.current;
    try {
      const next = await work();
      if (request === current.current) setStatus(next);
      return true;
    } catch (reason) {
      if (request === current.current) setError(messageOf(reason));
      return false;
    }
  }, []);
  // Opening the page brings the index up to date, so what it shows is what a search finds.
  useEffect(() => {
    setError("");
    void apply(() => api.knowledgeIndex(projectId));
    return () => { current.current += 1; };
  }, [apply, projectId, models]);
  const running = Boolean(status?.everywhere.job.running || status?.project?.job.running);
  useEffect(() => {
    if (!running) return;
    const timer = window.setTimeout(() => { void apply(() => api.knowledgeStatus(projectId)); }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [apply, projectId, running, status]);

  const change = async (label: string, work: () => Promise<KnowledgeStatusView>) => {
    setError("");
    setAdding(label);
    const done = await apply(work);
    setAdding("");
    return done;
  };
  return {
    status, error, adding,
    add: (where: KnowledgeWhere, source: { path: string } | { url: string }) =>
      change("path" in source ? source.path : source.url, () => api.addKnowledge(projectId, where, source)),
    remove: (where: KnowledgeWhere, id: string) => change("", () => api.removeKnowledge(projectId, where, id)),
    reload: () => change("", () => api.knowledgeIndex(projectId)),
    rebuild: () => change("", () => api.knowledgeIndex(projectId, true)),
    upload: async (where: KnowledgeWhere, files: NamedFile[]) => {
      if (!files.length) return;
      const failed: string[] = [];
      setError("");
      for (const [index, { name, file }] of files.entries()) {
        setAdding(files.length > 1 ? `${name} (${index + 1}/${files.length})` : name);
        try {
          await api.uploadKnowledge(projectId, where, name, file);
        } catch (reason) {
          failed.push(messageOf(reason));
        }
      }
      setAdding("");
      await apply(() => api.knowledgeIndex(projectId));
      if (failed.length) setError(failed.slice(0, 3).join("\n"));
    },
  };
}

export type Knowledge = ReturnType<typeof useKnowledge>;
