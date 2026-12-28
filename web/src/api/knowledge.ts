import { transport } from "../transport";
import type { KnowledgeFilesView, KnowledgeSearchView, KnowledgeStatusView, KnowledgeWhere } from "../types";
import { json, readFailure, settingsPath } from "./request";

/** The knowledge base, as part of `api`. */
export const knowledgeApi = {
  knowledgeStatus: (projectId: string | null) => json<KnowledgeStatusView>(`${settingsPath(projectId)}/knowledge/status`),
  /** Starts indexing in the background. */
  knowledgeIndex: (projectId: string | null, rebuild = false) => json<KnowledgeStatusView>(
    `${settingsPath(projectId)}/knowledge/index`, { method: "POST", body: JSON.stringify({ rebuild }) },
  ),
  addKnowledge: (
    projectId: string | null, where: KnowledgeWhere, source: { path: string } | { url: string },
  ) => json<KnowledgeStatusView>(
    `${settingsPath(projectId)}/knowledge/sources`, { method: "POST", body: JSON.stringify({ where, ...source }) },
  ),
  knowledgeFiles: (projectId: string | null, where: KnowledgeWhere, id: string) => json<KnowledgeFilesView>(
    `${settingsPath(projectId)}/knowledge/sources/files?${new URLSearchParams({ where, id })}`,
  ),
  removeKnowledge: (projectId: string | null, where: KnowledgeWhere, id: string) => json<KnowledgeStatusView>(
    `${settingsPath(projectId)}/knowledge/sources/remove`, { method: "POST", body: JSON.stringify({ where, id }) },
  ),
  uploadKnowledge: async (projectId: string | null, where: KnowledgeWhere, name: string, file: File) => {
    const body = new FormData();
    body.append("where", where);
    body.append("name", name);
    body.append("file", file);
    const response = await transport().request(`${settingsPath(projectId)}/knowledge/files`, { method: "POST", credentials: "same-origin", body });
    if (!response.ok) throw new Error((await readFailure(response)).message);
  },
  knowledgeSearch: (projectId: string | null, query: string, topK = 5) => json<KnowledgeSearchView>(
    `${settingsPath(projectId)}/knowledge/search`, { method: "POST", body: JSON.stringify({ query, top_k: topK }) },
  ),
};
