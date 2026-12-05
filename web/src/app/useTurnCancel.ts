import { useCallback, useRef } from "react";
import type { CommandOutcome } from "./useSessionStream";

/**
 * Stops the running turn. Until the server answers, repeated presses reuse the
 * same command id so a retry is not counted as a second cancel.
 */
export function useTurnCancel(sendCommand: (payload: Record<string, unknown>) => Promise<CommandOutcome>) {
  const pending = useRef<string | null>(null);
  return useCallback(async () => {
    const id = pending.current ?? crypto.randomUUID();
    pending.current = id;
    const outcome = await sendCommand({ type: "turn.cancel", command_id: id });
    if (outcome === "accepted" || outcome === "rejected") pending.current = null;
    return outcome;
  }, [sendCommand]);
}
