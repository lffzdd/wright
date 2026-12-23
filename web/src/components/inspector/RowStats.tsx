import type { Row } from "./changeRows";

/** Lines added and removed in one listed file. */
export function RowStats({ row }: { row: Row }) {
  if (row.binary) return "BIN";
  if (row.truncated) return "…";
  return <>
    <span className="add stat-add">+{row.additions ?? 0}</span><span className="del stat-del">−{row.deletions ?? 0}</span>
  </>;
}
