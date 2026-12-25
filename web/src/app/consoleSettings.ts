import { useEffect } from "react";
import { readShortcuts } from "./shortcuts";
import type { RuntimeSettingsView } from "../types";

export function consoleSettings(view: RuntimeSettingsView | null) {
  const values = new Map(view?.settings?.filter((row) => row.key.startsWith("ui.")).map((row) => [row.key, row.value]));
  return {
    sendWithModifier: values.get("ui.send_key") === "mod",
    restoreSession: values.get("ui.restore_session") !== false,
    terminalDock: values.get("ui.terminal_dock") === "bottom" ? "bottom" as const : "right" as const,
    reducedMotion: values.get("ui.reduce_motion") === true,
    notifications: values.get("ui.notifications") === true,
    approvalSound: values.get("ui.approval_sound") === true,
    accent: String(values.get("ui.accent") ?? "indigo"),
    messageSize: Number(values.get("ui.message_size") ?? 14),
    monoFont: values.get("ui.mono_font") === "system" ? "system" : "jetbrains",
    shortcuts: readShortcuts(values.get("ui.shortcuts")),
    codeWrap: values.get("ui.code_wrap") === true,
  };
}

/** The accent, code font and reduced motion reach the stylesheets as attributes of the document. */
export function useDocumentStyle({ accent, monoFont, reducedMotion }: ReturnType<typeof consoleSettings>) {
  useEffect(() => {
    document.documentElement.dataset.accent = accent;
    document.documentElement.dataset.mono = monoFont;
    document.documentElement.toggleAttribute("data-calm", reducedMotion);
  }, [accent, monoFont, reducedMotion]);
}
