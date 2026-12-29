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

// A message can be sent while the page still signs in; without this it would be turned away.
let signingIn: Promise<unknown> | null = null;

/** Exchanges the token of the address for a session. Other requests wait until that is done. */
export async function signIn(token: string): Promise<void> {
  const exchange = request("/api/v1/auth/exchange", { method: "POST", body: JSON.stringify({ token }) });
  const over = exchange.catch(() => undefined);
  signingIn = over;
  try { await exchange; } finally { if (signingIn === over) signingIn = null; }
}

export async function json<T>(path: string, init?: RequestInit): Promise<T> {
  if (signingIn) await signingIn;
  return request<T>(path, init);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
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
