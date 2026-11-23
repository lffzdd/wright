import { useEffect, useRef } from "react";
import { useT } from "../i18n";
import type { SessionSummary } from "../types";

export function useConsoleNotifications(sessions: SessionSummary[], enabled: boolean, playSound: boolean) {
  const tr = useT();
  const previous = useRef<Map<string, SessionSummary> | null>(null);
  const sound = useRef<AudioContext | null>(null);
  useEffect(() => {
    if (!playSound || typeof AudioContext === "undefined") return;
    const unlock = () => {
      sound.current ??= new AudioContext();
      void sound.current.resume().catch(() => undefined);
    };
    window.addEventListener("pointerdown", unlock, { once: true });
    return () => {
      window.removeEventListener("pointerdown", unlock);
      if (sound.current) void sound.current.close().catch(() => undefined);
      sound.current = null;
    };
  }, [playSound]);
  useEffect(() => {
    const baseline = previous.current;
    previous.current = new Map(sessions.map((session) => [session.session_id, session]));
    if (!baseline?.size) return;
    for (const session of sessions) {
      const old = baseline.get(session.session_id);
      if (!old) continue;
      const approval = Boolean(session.pending_interactions) && !old.pending_interactions;
      const finished = session.agent_status === "completed" && old.agent_status !== "completed";
      if (enabled && (approval || finished) && typeof Notification !== "undefined" && Notification.permission === "granted") {
        new Notification(tr(approval ? "web.notifications.permission" : "web.notifications.finished"), { body: session.user_goal });
      }
      const audio = sound.current;
      if (approval && playSound && audio?.state === "running") {
        const oscillator = audio.createOscillator();
        const gain = audio.createGain();
        gain.gain.value = .08;
        oscillator.frequency.value = 540;
        oscillator.connect(gain).connect(audio.destination);
        oscillator.start(); oscillator.stop(audio.currentTime + .12);
      }
    }
  }, [sessions, enabled, playSound, tr]);
}
