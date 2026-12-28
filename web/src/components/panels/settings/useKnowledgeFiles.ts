import { useEffect, useState } from "react";
import { api } from "../../../api";
import type { KnowledgeFilesView, KnowledgeSourceView, KnowledgeWhere } from "../../../types";
import { messageOf } from "./resources";

/** The files of one source, read again when indexing has changed it. */
export function useKnowledgeFiles(projectId: string | null, where: KnowledgeWhere, source: KnowledgeSourceView) {
  const [files, setFiles] = useState<KnowledgeFilesView | null>(null);
  const [error, setError] = useState("");
  const { id, state, documents, passages, skipped_count: skipped } = source;
  useEffect(() => {
    let current = true;
    api.knowledgeFiles(projectId, where, id).then((next) => {
      if (!current) return;
      setFiles(next);
      setError("");
    }, (reason) => { if (current) setError(messageOf(reason)); });
    return () => { current = false; };
  }, [projectId, where, id, state, documents, passages, skipped]);
  return { files, error };
}
