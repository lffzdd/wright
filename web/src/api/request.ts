import { present } from "../i18n";
import { transport } from "../transport";
import type { Grants } from "../types";

export class ApiError extends Error {
  constructor(message: string, public status: number, public latest?: Grants) { super(message); }
}

/** The reason in an error answer. A common failure has a code, explained in the interface language. */
export async function readFailure(response: Response): Promise<{ message: string; latest?: Grants }> {
  const { detail } = await response.json().catch(() => ({ detail: response.statusText }));
  const message = String(detail?.message ?? detail ?? response.statusText);
  return { message: present(detail?.code, detail?.params, message), latest: detail?.latest };
}

export async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await transport().request(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!response.ok) {
    const { message, latest } = await readFailure(response);
    throw new ApiError(message, response.status, latest);
  }
  return response.json() as Promise<T>;
}

export function settingsPath(projectId: string | null): string {
  return projectId ? `/api/v1/workspaces/${encodeURIComponent(projectId)}/settings` : "/api/v1/settings";
}
