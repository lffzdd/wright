import type { Work, WorkPatch } from "../types";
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
  setSessionWork: (id: string, work: string) => json<Record<string, unknown>>(
    `/api/v1/sessions/${id}/work`, { method: "PUT", body: JSON.stringify({ work }) },
  ),
};
