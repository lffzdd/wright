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
