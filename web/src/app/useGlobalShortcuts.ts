import { useEffect, useEffectEvent } from "react";
import { isEditableTarget, isImeComposing } from "../components/ui/keyboard";
import { DEFAULT_SHORTCUTS, keyCombination, type Shortcut } from "./shortcuts";

export type ShortcutActions = {
  overrides: Partial<Record<Shortcut, string>>;
  settingsOpen: () => boolean;
  toggleSettings: () => void;
  openSearch: () => void;
  newSession: () => void;
  cancelTurn: () => void;
  toggleSidebar: () => void;
  toggleInspector: () => void;
  toggleTerminal: () => void;
  openAside: () => void;
  /** Escape closes the topmost thing; each step returns true when it handled the key. */
  escapeSteps: Array<() => boolean>;
  /** Escape when nothing else claimed it. */
  dismissAll: () => void;
  /** Answers the pending approval with this choice; returns false when there is none to answer. */
  answerApproval: (choice: "deny" | "allow_once") => boolean;
};

/** Window-level keyboard shortcuts. Handlers always see the latest actions. */
export function useGlobalShortcuts(actions: ShortcutActions) {
  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || isImeComposing(event)) return;
    const binding = keyCombination(event);
    const shortcut = { ...DEFAULT_SHORTCUTS, ...actions.overrides };
    const handled = (run: () => void) => { event.preventDefault(); run(); };
    if (binding === shortcut.settings) return handled(actions.toggleSettings);
    if (actions.settingsOpen()) return;
    if (binding === shortcut.palette) return handled(actions.openSearch);
    if (binding === shortcut.newSession || (!actions.overrides.newSession && binding === "Mod+KeyN")) {
      return handled(actions.newSession);
    }
    if ((event.metaKey || event.ctrlKey) && event.key === ".") return handled(actions.cancelTurn);
    if (binding === shortcut.sidebar) return handled(actions.toggleSidebar);
    if (binding === shortcut.inspector) return handled(actions.toggleInspector);
    if (binding === shortcut.terminal) return handled(actions.toggleTerminal);
    if (binding === shortcut.aside) return handled(actions.openAside);
    const inEditable = isEditableTarget(event.target);
    if (event.key === "Escape") {
      if (actions.escapeSteps.some((step) => step())) {
        event.preventDefault();
        return;
      }
      if (!inEditable && actions.answerApproval("deny")) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      if (!inEditable) actions.dismissAll();
      return;
    }
    if (!inEditable && event.altKey && event.key === "Enter" && actions.answerApproval("allow_once")) {
      event.preventDefault();
      event.stopPropagation();
    }
  });

  useEffect(() => {
    const listener = (event: KeyboardEvent) => onKeyDown(event);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);
}
