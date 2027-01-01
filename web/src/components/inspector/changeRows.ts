import type { GitChange, GitChangeScope, ReviewChange } from "../../types";

/** A changed file as the Changes panel lists it; session rows carry their review record. */
export type Row = GitChange & { review?: ReviewChange };
export type Group = GitChangeScope | "session" | "turn";

export const splitPath = (path: string) => {
  const index = path.lastIndexOf("/");
  return index < 0 ? ["", path] : [path.slice(0, index + 1), path.slice(index + 1)];
};
/** The line of the new file where its first change starts. */
export function firstLine(patch?: string): number | undefined {
  const lines = patch?.split("\n") ?? [];
  const start = lines.findIndex((line) => line.startsWith("@@ "));
  const from = Number(/\+(\d+)/.exec(lines[start] ?? "")?.[1]);
  if (!from) return undefined;
  const before = lines.slice(start + 1).findIndex((line) => !line.startsWith(" "));
  return from + Math.max(0, before);
}
/** How many lines a diff takes up, without the lines about the file before its first change. */
export const diffLines = (patch: string) => patch.slice(Math.max(0, patch.search(/^@@ /m))).trimEnd().split("\n").length;
/** Git reports untracked files as "??"; they read as additions. */
export const kindLetter = (status: string) => status[0] === "?" ? "A" : (status[0] || "M");
export const sumStats = (rows: Array<{ additions?: number | null; deletions?: number | null }>) => rows.reduce(
  (sum, row) => ({ add: sum.add + (row.additions ?? 0), del: sum.del + (row.deletions ?? 0) }),
  { add: 0, del: 0 },
);
const REVIEW_STATUS: Record<string, string> = { add: "A", delete: "D" };
/** A session review row in the shape of a git row; a rename shows once, under its new path. */
export function sessionRows(changes: ReviewChange[]): Row[] {
  // A session diff is about recorded Agent writes, not every old dirty
  // file saved in the journal baseline. One turn's changes carry no state, and all of them count.
  const recorded = changes.filter((item) => item.state === undefined
    || item.origin === "task" || ["task", "accepted", "conflict", "unsafe"].includes(item.state ?? ""));
  const renamedAway = (item: ReviewChange) => item.display_kind === "rename" && item.kind === "delete"
    && changes.some((other) => other.path === item.rename_with && other.rename_with === item.path);
  return recorded.filter((item) => !renamedAway(item)).map((item) => {
    const renamed = item.display_kind === "rename";
    return {
      path: item.path,
      old_path: renamed && item.kind !== "delete" ? item.rename_with : undefined,
      status: renamed ? "R" : REVIEW_STATUS[item.kind ?? ""] ?? "M",
      additions: item.additions, deletions: item.deletions, binary: item.binary,
      truncated: item.truncated, reason: item.reason, patch: item.patch, review: item,
    };
  });
}
