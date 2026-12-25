/** A token count as every page writes it: 950, 1.5K, 128K, 24.93M, in either language. */
export function formatTokens(tokens: number): string {
  if (tokens < 1_000) return String(Math.round(tokens));
  if (tokens < 99_950) return `${Number((tokens / 1_000).toFixed(1))}K`;
  if (tokens < 999_500) return `${Math.round(tokens / 1_000)}K`;
  return `${Number((tokens / 1_000_000).toFixed(2))}M`;
}
