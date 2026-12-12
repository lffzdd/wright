import { useT } from "../../i18n";

/** Cached share of input, as a whole percent; null with no input. */
export function cacheShare(cached: number, input: number): number | null {
  return input > 0 ? Math.round((cached / input) * 100) : null;
}

/**
 * Worth a look: a sizable input that the provider's cache barely served, which
 * usually means the start of the prompt changed between requests. A first
 * request has nothing cached yet, so a single request is never flagged.
 */
export function cacheLow(cached: number, input: number, requests = 2): boolean {
  const share = cacheShare(cached, input);
  return requests > 1 && input >= 20_000 && share !== null && share < 30;
}

/** "Cached 89%", amber when {@link cacheLow}. Nothing without input. */
export function CacheRate({ cached, input, requests, className = "" }: {
  cached: number; input: number; requests?: number; className?: string;
}) {
  const tr = useT();
  const share = cacheShare(cached, input);
  if (share === null) return null;
  const low = cacheLow(cached, input, requests);
  return <span className={`cache-rate ${className}`.trim()} data-low={low || undefined}
    title={tr(low ? "web.usage.cache_low_hint" : "web.usage.cache_hint")}>
    {tr("web.usage.cached", { percent: share })}
  </span>;
}
