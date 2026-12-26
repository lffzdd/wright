import { useEffect, useState } from "react";
import { api } from "../../api";

const POLL_MS = 2000;

/**
 * Whether a command is running in one of the project's shells, so the uncommitted files are read again when it
 * ends. Not needed while the terminal is open: its own sockets report it. Polls only while the project has shells.
 */
export function useShellsBusy(projectId: string | null, watching: boolean) {
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setBusy(false);
    if (!projectId || !watching) return;
    let current = true;
    let timer: number | undefined;
    const check = () => {
      api.terminals(projectId).then((view) => {
        if (!current) return;
        setBusy(view.terminals.some((shell) => shell.busy));
        // Shells are opened from the panel, so none now means none until it opens again.
        if (view.terminals.length > 0) timer = window.setTimeout(check, POLL_MS);
      }).catch(() => undefined);
    };
    check();
    return () => { current = false; window.clearTimeout(timer); };
  }, [projectId, watching]);
  return busy;
}
