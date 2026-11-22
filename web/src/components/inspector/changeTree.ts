/** Below this many files a flat list reads faster than directory headers. */
const DIRECTORY_GROUP_MIN = 10;

/** One entry of a long list: a lone file keeps its full path, a directory of two or more gets a header. */
export type ListEntry<T> = { kind: "file"; row: T } | { kind: "dir"; dir: string; rows: T[] };

const dirOf = (path: string) => {
  const index = path.lastIndexOf("/");
  return index < 0 ? "" : path.slice(0, index + 1);
};

const entryKey = <T extends { path: string }>(entry: ListEntry<T>) => entry.kind === "dir" ? entry.dir : entry.row.path;

function groupByDirectory<T extends { path: string }>(rows: T[]): ListEntry<T>[] {
  const byDir = new Map<string, T[]>();
  for (const row of rows) byDir.set(dirOf(row.path), [...(byDir.get(dirOf(row.path)) ?? []), row]);
  const entries = [...byDir].flatMap(([dir, items]): ListEntry<T>[] => dir && items.length >= 2
    ? [{ kind: "dir", dir, rows: items }]
    : items.map((row) => ({ kind: "file", row })));
  return entries.sort((a, b) => entryKey(a).localeCompare(entryKey(b)));
}

/** Group a long list by directory; shorter lists stay flat in the given order. */
export function layoutRows<T extends { path: string }>(rows: T[]): ListEntry<T>[] {
  if (rows.length < DIRECTORY_GROUP_MIN) return rows.map((row) => ({ kind: "file", row }));
  const entries = groupByDirectory(rows);
  return entries.some((entry) => entry.kind === "dir") ? entries : rows.map((row) => ({ kind: "file", row }));
}
