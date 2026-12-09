import { useEffect, useState } from "react";
import { api } from "../api";
import type { SessionSummary } from "../types";

/**
 * Archived sessions, fetched only while their section is unfolded. `changed`
 * is the main list: when it changes, an archive, restore or delete just
 * happened, so the archived list is read again.
 */
export function useArchivedSessions(open: boolean, changed: unknown) {
  const [items, setItems] = useState<SessionSummary[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    let live = true;
    api.sessions(true, true)
      .then((rows) => { if (live) { setItems(rows); setError(""); } })
      .catch((reason: unknown) => { if (live) setError(String(reason instanceof Error ? reason.message : reason)); });
    return () => { live = false; };
  }, [open, changed]);
  return { items, error };
}
