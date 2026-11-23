import type { ReactNode } from "react";

/** Highlight the active mention query inside a file path, as in the original Loom suggest popup. */
export function highlightMentionPath(label: string, query: string): ReactNode {
  if (!query) return label;
  const lower = label.toLowerCase();
  const index = lower.indexOf(query.toLowerCase());
  if (index < 0) return label;
  const end = index + query.length;
  return <>{label.slice(0, index)}<b>{label.slice(index, end)}</b>{label.slice(end)}</>;
}