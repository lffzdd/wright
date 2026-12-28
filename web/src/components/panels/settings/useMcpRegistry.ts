import { useEffect, useState } from "react";
import { api } from "../../../api";
import type { McpListing } from "../../../types";

const PAUSE = 350;
type Answer = { query: string; servers: McpListing[]; error: string };

/** Searches the public registry once typing pauses. One letter would match nearly everything. */
export function useMcpRegistry(typed: string) {
  const query = typed.trim();
  const asked = query.length > 1;
  const [answer, setAnswer] = useState<Answer | null>(null);
  useEffect(() => {
    if (!asked) return undefined;
    let current = true;
    const timer = window.setTimeout(() => {
      api.searchMcpRegistry(query)
        .then(({ servers }): Answer => ({ query, servers, error: "" }))
        .catch((reason: unknown): Answer => (
          { query, servers: [], error: reason instanceof Error ? reason.message : String(reason) }))
        .then((next) => { if (current) setAnswer(next); });
    }, PAUSE);
    return () => { current = false; window.clearTimeout(timer); };
  }, [asked, query]);
  const known = asked && answer?.query === query ? answer : null;
  return { asked, busy: asked && !known, servers: known?.servers ?? [], error: known?.error ?? "" };
}
