import { useEffect } from "react";
import { DEFAULT_FONT, fontStack } from "./fonts";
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
    textFont: fontStack("text", String(values.get("ui.text_font") ?? DEFAULT_FONT.text)),
    codeFont: fontStack("code", String(values.get("ui.mono_font") ?? DEFAULT_FONT.code)),
    codeSize: Number(values.get("ui.code_size") ?? 13),
    shortcuts: readShortcuts(values.get("ui.shortcuts")),
    codeWrap: values.get("ui.code_wrap") === true,
  };
}

/** The accent, fonts, code size and reduced motion reach the stylesheets through the document. */
export function useDocumentStyle(
  { accent, textFont, codeFont, codeSize, reducedMotion }: ReturnType<typeof consoleSettings>,
) {
  useEffect(() => {
    document.documentElement.dataset.accent = accent;
    document.documentElement.toggleAttribute("data-calm", reducedMotion);
  }, [accent, reducedMotion]);
  useEffect(() => {
    const { style } = document.documentElement;
    style.setProperty("--font-message", textFont);
    style.setProperty("--font-mono", codeFont);
    style.setProperty("--code-size", `${codeSize}px`);
  }, [textFont, codeFont, codeSize]);
}
