import { useState } from "react";

export type TerminalPlacement = "inspector" | "bottom";

const RATIO_KEY = "wright.terminal.ratio";
const HEIGHT_KEY = "wright.terminal.height";
export const TERMINAL_RATIO_DEFAULT = 0.42;
export const TERMINAL_HEIGHT_DEFAULT = 260;

function stored(key: string, fallback: number) {
  try {
    const value = Number(localStorage.getItem(key));
    return Number.isFinite(value) && value > 0 ? value : fallback;
  } catch {
    return fallback;
  }
}

function remember(key: string, value: number) {
  try { localStorage.setItem(key, String(value)); } catch { /* Private browsing can disable storage. */ }
}

/**
 * Whether the terminal is open and how it sits: in the inspector's lower part or under the
 * conversation. `settingDock` is the saved choice; the panel's dock button overrides it until the
 * setting changes. Narrow screens always use the bottom, so there the dock button is not offered.
 * Opening it brings where it sits into view: the inspector, or, on narrow screens where the
 * inspector covers the page, the page. Moving it into the inspector opens that too.
 */
export function useTerminalPanel(
  settingDock: "right" | "bottom", compact: boolean, inspector?: { open: () => void; close: () => void },
) {
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [override, setOverride] = useState<TerminalPlacement | null>(null);
  // A new saved choice replaces the button's override.
  const [lastSetting, setLastSetting] = useState(settingDock);
  if (lastSetting !== settingDock) {
    setLastSetting(settingDock);
    setOverride(null);
  }
  const [ratio, setRatioState] = useState(() => stored(RATIO_KEY, TERMINAL_RATIO_DEFAULT));
  const [height, setHeightState] = useState(() => stored(HEIGHT_KEY, TERMINAL_HEIGHT_DEFAULT));
  const saved: TerminalPlacement = settingDock === "bottom" ? "bottom" : "inspector";
  const chosen = override ?? saved;
  const placement: TerminalPlacement = compact ? "bottom" : chosen;
  return {
    open, collapsed, maximized, placement, ratio, height, canDock: !compact,
    toggle: () => {
      if (!open && compact) inspector?.close();
      else if (!open && placement === "inspector") inspector?.open();
      setOpen(!open);
    },
    show: () => { setOpen(true); setCollapsed(false); },
    close: () => { setOpen(false); setMaximized(false); },
    toggleCollapsed: () => { setCollapsed((value) => !value); setMaximized(false); },
    toggleMaximized: () => { setMaximized((value) => !value); setCollapsed(false); },
    switchDock: () => {
      const next = chosen === "inspector" ? "bottom" : "inspector";
      if (next === "inspector") inspector?.open();
      setOverride(next);
    },
    setRatio: (value: number) => { setRatioState(value); remember(RATIO_KEY, value); },
    setHeight: (value: number) => { setHeightState(value); remember(HEIGHT_KEY, value); },
  };
}

export type TerminalPanelState = ReturnType<typeof useTerminalPanel>;
