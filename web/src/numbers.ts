/** A token count as every page writes it: 950, 1.5K, 128K, 24.93M, in either language. */
export function formatTokens(tokens: number): string {
  if (tokens < 1_000) return String(Math.round(tokens));
  if (tokens < 99_950) return `${Number((tokens / 1_000).toFixed(1))}K`;
  if (tokens < 999_500) return `${Math.round(tokens / 1_000)}K`;
  return `${Number((tokens / 1_000_000).toFixed(2))}M`;
}

export function formatElapsed(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${String(seconds % 60).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

/** How long a finished step took: 518ms, 24.1s, 3m 14s. */
export function formatDuration(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return ms < 59_950 ? `${(ms / 1000).toFixed(1)}s` : formatElapsed(Math.round(ms / 1000) * 1000);
}
