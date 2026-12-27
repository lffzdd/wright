import { useState } from "react";
import { isTerminalTab, type TabId } from "../components/inspector/panelTabs";

export type TerminalPlacement = "inspector" | "bottom";

const HEIGHT_KEY = "wright.terminal.height";
export const TERMINAL_HEIGHT_DEFAULT = 260;

function storedHeight() {
  try {
    const value = Number(localStorage.getItem(HEIGHT_KEY));
    return Number.isFinite(value) && value > 0 ? value : TERMINAL_HEIGHT_DEFAULT;
  } catch {
    return TERMINAL_HEIGHT_DEFAULT;
  }
}

function rememberHeight(value: number) {
  try { localStorage.setItem(HEIGHT_KEY, String(value)); } catch { /* Private browsing can disable storage. */ }
}

/** The side panel as the terminal sees it: whether a terminal tab is in front there, and how to get to one. */
export type TerminalHost = { showing: boolean; show: () => void; leave: () => void; close: () => void };

export const terminalHost = (
  inspector: { open: boolean; tab: TabId; close: () => void }, showTab: (tab: "terminal" | "leave-terminal") => void,
): TerminalHost => ({
  showing: inspector.open && isTerminalTab(inspector.tab),
  show: () => showTab("terminal"), leave: () => showTab("leave-terminal"), close: inspector.close,
});

/**
 * Where the terminal sits: as tabs of the side panel, or in a panel of its own under the conversation.
 * `settingDock` is the saved choice; moving it overrides that until the setting changes. Narrow screens
 * always use the bottom, where the side panel would cover it, so opening it there closes the side panel.
 */
export function useTerminalPanel(settingDock: "right" | "bottom", compact: boolean, host?: TerminalHost) {
  const [bottomOpen, setBottomOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [override, setOverride] = useState<TerminalPlacement | null>(null);
  // A new saved choice replaces the button's override.
  const [lastSetting, setLastSetting] = useState(settingDock);
  if (lastSetting !== settingDock) {
    setLastSetting(settingDock);
    setOverride(null);
  }
  const [height, setHeightState] = useState(storedHeight);
  const saved: TerminalPlacement = settingDock === "bottom" ? "bottom" : "inspector";
  const chosen = override ?? saved;
  const placement: TerminalPlacement = compact ? "bottom" : chosen;
  const open = placement === "bottom" ? bottomOpen : Boolean(host?.showing);
  const show = () => {
    if (placement === "inspector") { host?.show(); return; }
    if (compact) host?.close();
    setBottomOpen(true);
  };
  const toggle = () => {
    if (!open) show();
    else if (placement === "inspector") host?.leave();
    else setBottomOpen(false);
  };
  return {
    open, collapsed, maximized, placement, chosen, height, canDock: !compact, show, toggle,
    close: () => { setBottomOpen(false); setMaximized(false); },
    toggleCollapsed: () => { setCollapsed((value) => !value); setMaximized(false); },
    toggleMaximized: () => { setMaximized((value) => !value); setCollapsed(false); },
    /** Moves it to the other place, and shows it there. */
    switchDock: () => {
      const next = chosen === "inspector" ? "bottom" : "inspector";
      setOverride(next);
      setBottomOpen(next === "bottom");
      if (next === "inspector") host?.show();
    },
    setHeight: (value: number) => { setHeightState(value); rememberHeight(value); },
  };
}

export type TerminalPanelState = ReturnType<typeof useTerminalPanel>;
