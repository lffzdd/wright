import { json } from "../../../api";

/** Where the session's branch stands, from this computer alone. */
export type BranchState = {
  branch: string;
  /** The branch it goes back into; empty while the session works on that one itself. */
  base?: string;
  remote?: string;
  commits?: number;
  unpushed?: number;
  pushed?: boolean;
  /** The remote has commits that are not here. */
  behind?: boolean;
  uncommitted?: number;
  merged?: boolean;
  can_merge?: boolean;
  subjects?: string[];
  /** What the session is about, on one short line. */
  title?: string;
  template?: string;
};

export type PullRequestCheck = {
  name: string; state: "passed" | "failed" | "running" | "skipped"; url: string; summary: string;
};
export type PullRequestRemark = { author: string; text: string; url: string; path: string; line: number | null;
  /** Set for a comment at a line, which can be marked as resolved. */
  thread?: string;
};
export type PullRequest = {
  number: number; title: string; url: string; state: "open" | "merged" | "closed"; draft: boolean; base: string;
  commit: string; checks: PullRequestCheck[]; remarks: PullRequestRemark[]; review: string;
  merge: "ready" | "conflicts" | "blocked" | "behind" | "unknown";
};

const post = <T,>(path: string, body: unknown = {}) => json<T>(path, { method: "POST", body: JSON.stringify(body) });
const of = (id: string) => `/api/v1/sessions/${id}`;

/** `message` commits what is not committed yet; without it that stays out. */
export const branchApi = {
  state: (id: string) => json<BranchState>(`${of(id)}/branch`),
  push: (id: string, message = "") => post<BranchState>(`${of(id)}/branch/push`, { message }),
  message: (id: string) => post<{ message: string }>(`${of(id)}/branch/message`),
  mergeHere: (id: string, message = "") => post<{ merged: boolean; conflicts: string[] }>(
    `${of(id)}/branch/merge`, { message }),
  finish: (id: string) => post<{ removed: boolean; reason: string; path: string }>(`${of(id)}/branch/finish`),
  pullRequest: (id: string) => json<{ pull_request: PullRequest | null }>(`${of(id)}/pull-request`),
  open: (id: string, body: { title: string; body: string; draft: boolean; include_uncommitted: boolean }) =>
    post<{ url: string; number: number }>(`${of(id)}/pull-request`, body),
  text: (id: string) => post<{ title: string; body: string }>(`${of(id)}/pull-request/text`),
  problems: (id: string, kind: "checks" | "comments") => json<{ name: string; text: string }>(
    `${of(id)}/pull-request/problems?kind=${kind}`),
  resolve: (id: string, thread: string) => post<{ resolved: boolean }>(`${of(id)}/pull-request/resolve`, { thread }),
  merge: (id: string, commit: string) => post<{ merged: boolean }>(`${of(id)}/pull-request/merge`, { commit }),
};
