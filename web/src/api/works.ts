import type { RunRefusals, RunsBeside, SharedWork, Work, WorkChecks, WorkDraft, WorkPatch, WorksRecent, WorksView } from "../types";
import { json } from "./request";

/** The test questions of a work, or one thing to do with them. Each answers with how they are then. */
const checks = (work: string, projectId: string | null, action = "", init?: RequestInit) => json<WorkChecks>(
  `/api/v1/works/${encodeURIComponent(work)}/checks${action}?project_id=${encodeURIComponent(projectId ?? "")}`, init,
);

/** The agents someone put together from blocks, as part of `api`. */
export const worksApi = {
  works: () => json<WorksView>("/api/v1/works"),
  /** What each did last in a project, besides its conversations, and its tokens of this month. */
  worksRecent: (projectId: string) => json<WorksRecent>(`/api/v1/workspaces/${encodeURIComponent(projectId)}/works/recent`),
  /** Someone knows how it went, so it is not pointed out any more. */
  scheduledRun: (projectId: string, runId: string) => json<RunsBeside>(
    `/api/v1/workspaces/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}`),
  seeRun: (projectId: string, runId: string) => json<{ seen: boolean }>(
    `/api/v1/workspaces/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/seen`, { method: "POST" },
  ),
  runRefusals: (projectId: string, runId: string) => json<RunRefusals>(
    `/api/v1/workspaces/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/refused`,
  ),
  /** Allow one of them for the project. */
  allowRefused: (projectId: string, runId: string, item: string) => json<RunRefusals>(
    `/api/v1/workspaces/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/refused/${item}/allow`,
    { method: "POST" },
  ),
  newWork: (values: WorkPatch) => json<Work>("/api/v1/works", { method: "POST", body: JSON.stringify(values) }),
  /** What these changes come to. Nothing is saved. */
  previewWork: (work: string, values: WorkPatch) => json<Work>(
    "/api/v1/works/preview", { method: "POST", body: JSON.stringify({ work, values }) },
  ),
  /** Only the fields given change. */
  saveWork: (id: string, values: WorkPatch) => json<Work>(
    `/api/v1/works/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(values) },
  ),
  /** One that comes with Wright is as it came again. */
  deleteWork: (id: string) => json<WorksView>(`/api/v1/works/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** The work as one file to give to someone. */
  shareWork: (id: string) => json<{ file_name: string; text: string }>(`/api/v1/works/${encodeURIComponent(id)}/file`),
  /** What a model would put together from a sentence, or make of the one given. Nothing is saved. */
  draftWork: (text: string, projectId: string | null, model: string, work?: WorkPatch) => json<WorkDraft>("/api/v1/works/draft", {
    method: "POST", body: JSON.stringify({ text, project_id: projectId ?? "", model, work }),
  }),
  readSharedWork: (text: string) => json<SharedWork>("/api/v1/works/read", { method: "POST", body: JSON.stringify({ text }) }),
  importWork: (text: string) => json<{ works: Work[]; id: string }>(
    "/api/v1/works/import", { method: "POST", body: JSON.stringify({ text }) },
  ),
  workChecks: (work: string, projectId: string | null) => checks(work, projectId),
  keepCheck: (work: string, projectId: string | null, kept: {
    prompt: string; session_id: string; answer: string; call_id?: string; tokens?: number;
  }) => checks(work, projectId, "", { method: "POST", body: JSON.stringify(kept) }),
  /** Without ids all of them. */
  runChecks: (work: string, projectId: string | null, ids: string[] = [], draft?: WorkPatch | null) => checks(work, projectId, "/run", {
    method: "POST", body: JSON.stringify({ project_id: projectId ?? "", ids, draft }),
  }),
  stopChecks: (work: string, projectId: string | null) => checks(work, projectId, "/stop", { method: "POST" }),
  acceptCheck: (work: string, projectId: string | null, id: string) => (
    checks(work, projectId, `/${id}/accept`, { method: "POST" })
  ),
  removeCheck: (work: string, projectId: string | null, id: string) => (
    checks(work, projectId, `/${id}`, { method: "DELETE" })
  ),
  setSessionWork: (id: string, work: string, draft?: WorkPatch | null) => json<Record<string, unknown>>(
    `/api/v1/sessions/${id}/work`, { method: "PUT", body: JSON.stringify({ work, draft }) },
  ),
};
