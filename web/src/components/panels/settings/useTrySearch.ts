import { useState } from "react";
import { api } from "../../../api";
import type { KnowledgeSearchView } from "../../../types";
import { messageOf } from "./resources";

/** One search of the knowledge base at a time; the last answer stays while the next is on its way. */
export function useTrySearch(projectId: string | null) {
  const [searching, setSearching] = useState(false);
  const [found, setFound] = useState<(KnowledgeSearchView & { query: string }) | null>(null);
  const [error, setError] = useState("");
  const search = async (query: string) => {
    if (!query || searching) return;
    setSearching(true);
    setError("");
    try {
      setFound({ ...await api.knowledgeSearch(projectId, query), query });
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSearching(false);
    }
  };
  return { searching, found, error, search };
}
