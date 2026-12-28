import type { SharedWork, Work, WorkDraft, WorkPatch } from "../types";
import { json } from "./request";

/** The agents someone put together from blocks, as part of `api`. */
export const worksApi = {
  works: () => json<{ works: Work[] }>("/api/v1/works"),
  newWork: (values: WorkPatch) => json<Work>("/api/v1/works", { method: "POST", body: JSON.stringify(values) }),
  /** Only the fields given change. */
  saveWork: (id: string, values: WorkPatch) => json<Work>(
    `/api/v1/works/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(values) },
  ),
  /** One that comes with Wright is as it came again. */
  deleteWork: (id: string) => json<{ works: Work[] }>(`/api/v1/works/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** The work as one file to give to someone. */
  shareWork: (id: string) => json<{ file_name: string; text: string }>(`/api/v1/works/${encodeURIComponent(id)}/file`),
  /** What a model would put together from a sentence. Nothing is saved. */
  draftWork: (text: string, projectId: string | null) => json<WorkDraft>("/api/v1/works/draft", {
    method: "POST", body: JSON.stringify({ text, project_id: projectId ?? "" }),
  }),
  readSharedWork: (text: string) => json<SharedWork>("/api/v1/works/read", { method: "POST", body: JSON.stringify({ text }) }),
  importWork: (text: string) => json<{ works: Work[]; id: string }>(
    "/api/v1/works/import", { method: "POST", body: JSON.stringify({ text }) },
  ),
  setSessionWork: (id: string, work: string) => json<Record<string, unknown>>(
    `/api/v1/sessions/${id}/work`, { method: "PUT", body: JSON.stringify({ work }) },
  ),
};
