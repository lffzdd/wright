import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type { UserTerminal } from "../../types";

export type UserShells = {
  /** Null until the first answer; false with a reason on platforms without a pseudo-terminal. */
  available: boolean | null;
  reason: string;
  shells: UserTerminal[];
  error: string;
  open: () => Promise<UserTerminal | null>;
  close: (terminalId: string) => Promise<void>;
  rename: (terminalId: string, title: string) => Promise<void>;
  /** Marks a shell as ended once its stream reports the exit. */
  ended: (terminalId: string, code: number | null) => void;
  /** Records that a command started or finished in a shell. */
  setBusy: (terminalId: string, busy: boolean) => void;
};

const message = (error: unknown) => error instanceof Error ? error.message : String(error);

/** The project's interactive shells; they outlive the panel, so a reload finds them again. */
export function useUserShells(projectId: string | null): UserShells {
  const [available, setAvailable] = useState<boolean | null>(null);
  const [reason, setReason] = useState("");
  const [shells, setShells] = useState<UserTerminal[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    setShells([]); setError(""); setAvailable(null); setReason("");
    if (!projectId) return;
    let current = true;
    api.terminals(projectId).then((view) => {
      if (!current) return;
      setAvailable(view.available);
      setReason(view.reason ?? "");
      setShells(view.terminals ?? []);
    }).catch((failure) => {
      if (!current) return;
      setAvailable(false);
      setReason(message(failure));
    });
    return () => { current = false; };
  }, [projectId]);
  const open = useCallback(async () => {
    if (!projectId) return null;
    setError("");
    try {
      const shell = await api.openTerminal(projectId, { cols: 80, rows: 24 });
      setShells((list) => [...list, shell]);
      return shell;
    } catch (failure) {
      setError(message(failure));
      return null;
    }
  }, [projectId]);
  const close = useCallback(async (terminalId: string) => {
    setShells((list) => list.filter((item) => item.terminal_id !== terminalId));
    await api.closeTerminal(terminalId).catch(() => undefined);
  }, []);
  const rename = useCallback(async (terminalId: string, title: string) => {
    try {
      const renamed = await api.renameTerminal(terminalId, title);
      setShells((list) => list.map((item) => item.terminal_id === terminalId ? renamed : item));
    } catch (failure) {
      setError(message(failure));
    }
  }, []);
  const ended = useCallback((terminalId: string, code: number | null) => {
    setShells((list) => list.map((item) => item.terminal_id === terminalId
      ? { ...item, running: false, busy: false, exit_code: code }
      : item));
  }, []);
  const setBusy = useCallback((terminalId: string, busy: boolean) => {
    setShells((list) => list.map((item) => item.terminal_id === terminalId ? { ...item, busy } : item));
  }, []);
  return { available, reason, shells, error, open, close, rename, ended, setBusy };
}
