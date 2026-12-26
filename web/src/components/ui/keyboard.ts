import { useEffect, useRef, type KeyboardEvent as ReactKeyboardEvent } from "react";

const EDITABLE = 'input, textarea, select, [contenteditable="true"], [contenteditable=""], .shell-view, .xterm';
const BUSY_FOCUS = `${EDITABLE}, [role="dialog"], [role="alertdialog"]`;
const FOCUSABLE = [
  'button:not([disabled]):not([tabindex="-1"])',
  "a[href]",
  'input:not([disabled]):not([tabindex="-1"])',
  'select:not([disabled]):not([tabindex="-1"])',
  'textarea:not([disabled]):not([tabindex="-1"])',
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

type KeyLike = {
  isComposing?: boolean;
  keyCode?: number;
  nativeEvent?: { isComposing?: boolean; keyCode?: number };
};

/** True while an IME (e.g. Chinese/Japanese/Korean) is composing; Enter and Escape belong to the IME first. */
export function isImeComposing(event: KeyLike): boolean {
  const native = event.nativeEvent;
  return Boolean(event.isComposing || native?.isComposing || event.keyCode === 229 || native?.keyCode === 229);
}

/** True when a keyboard event comes from a form control, contenteditable element, or live terminal. */
export function isEditableTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && Boolean(target.closest(EDITABLE));
}

/** True when an approval or question card may safely take focus without interrupting active typing or a dialog. */
export function canAutoFocusCard(): boolean {
  const active = document.activeElement;
  if (!active || active === document.body || active === document.documentElement) return true;
  return !(active instanceof HTMLElement && active.closest(BUSY_FOCUS));
}

/** Cycles Tab / Shift+Tab inside an open modal dialog. */
export function trapTabKey(
  container: HTMLElement | null,
  event: Pick<ReactKeyboardEvent, "key" | "shiftKey" | "defaultPrevented" | "preventDefault">,
): void {
  if (event.key !== "Tab" || event.defaultPrevented || !container) return;
  const all = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE))
    .filter((node) => node.tabIndex >= 0 && !node.closest("[hidden], [inert]"));
  const visible = all.filter((node) => node.getClientRects().length > 0);
  const controls = visible.length ? visible : all;
  if (!controls.length) return;
  const first = controls[0];
  const last = controls[controls.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (event.shiftKey && (active === first || !active || !container.contains(active))) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (active === last || !active || !container.contains(active))) {
    event.preventDefault();
    first.focus();
  }
}

/** Saves the active element when a modal opens and restores focus to it when it closes. */
export function useRestoreFocus(active = true): void {
  // Capture before commit so child `autoFocus` inputs do not overwrite the opener.
  const saved = useRef<Element | null>(typeof document === "undefined" ? null : document.activeElement);
  useEffect(() => {
    if (!active) return;
    const target = saved.current;
    return () => {
      if (target instanceof HTMLElement && target.isConnected && target !== document.body) {
        target.focus({ preventScroll: true });
      }
    };
  }, [active]);
}
