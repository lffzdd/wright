import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { SandboxStatus } from "../../types";

export function useShellReadiness(sessionId: string, enabled: boolean) {
  const [state, setState] = useState<{
    sessionId: string; status?: SandboxStatus | null; error?: string; busy?: boolean; checked?: boolean;
  }>({ sessionId });
  const [attempt, setAttempt] = useState(0);
  const initializing = useRef(false);
  const active = useRef(sessionId);
  active.current = sessionId;
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let timer: number;
    const refresh = async () => {
      try {
        const grants = await api.grants(sessionId);
        if (!cancelled) setState((current) => ({
          sessionId, status: grants.sandbox, checked: true, busy: initializing.current,
          error: grants.sandbox?.available || current.sessionId !== sessionId ? "" : current.error,
        }));
      } catch (error) {
        if (!cancelled) setState({
          sessionId, checked: true, busy: initializing.current,
          error: error instanceof Error ? error.message : String(error),
        });
      }
      if (!cancelled) timer = window.setTimeout(refresh, 1500);
    };
    void refresh();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [sessionId, enabled, attempt]);
  const initialize = async () => {
    if (initializing.current) return;
    initializing.current = true;
    setState((current) => ({ ...current, sessionId, busy: true, error: "" }));
    try {
      const status = await api.sandbox(sessionId, "setup");
      if (active.current === sessionId) setState({ sessionId, status, checked: true });
    } catch (error) {
      if (active.current === sessionId) setState((current) => ({
        ...current, busy: false, error: error instanceof Error ? error.message : String(error),
      }));
    }
    finally { initializing.current = false; }
  };
  return {
    ...(state.sessionId === sessionId ? state : {}),
    initialize,
    refresh: () => { setState({ sessionId }); setAttempt((value) => value + 1); },
  };
}
