import { useCallback, useEffect, useRef, useState } from "react";
import { onPhone, transport } from "../transport";
import type { SectionId } from "../components/panels/settings/entries";
import { MESSAGE_BOX } from "./useWorkspaceLayout";

/** `elsewhere` is called on a phone when a certain section is asked for: the settings are only on the computer. */
export function useSettingsDialog(elsewhere: () => void) {
  const [section, setSection] = useState<SectionId>("general");
  const [shown, setShown] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [generation, setGeneration] = useState(0);
  const openRef = useRef(false);
  const opener = useRef<HTMLElement | null>(null);
  const restoreFocus = useRef(false);
  const exitTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(exitTimer.current), []);

  useEffect(() => {
    if (shown || !restoreFocus.current) return;
    restoreFocus.current = false;
    const target = opener.current;
    if (target?.isConnected && target.getClientRects().length && !target.closest("[inert]")) {
      target.focus({ preventScroll: true });
      if (document.activeElement === target) return;
    }
    const fallback = document.querySelector<HTMLElement>(".rail-toggle")
      ?? document.querySelector<HTMLElement>(`.workspace-grid ${MESSAGE_BOX}`);
    fallback?.focus({ preventScroll: true });
  }, [shown]);

  const notThere = useRef(elsewhere);
  notThere.current = elsewhere;

  const open = useCallback((next?: SectionId, trigger?: HTMLElement | null) => {
    if (onPhone()) {
      if (next) notThere.current();
      else transport().aboutPhone?.();
      return;
    }
    if (next) setSection(next);
    if (openRef.current) return;
    window.clearTimeout(exitTimer.current);
    opener.current = trigger ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    openRef.current = true;
    setGeneration((value) => value + 1);
    setMounted(true);
    setShown(true);
  }, []);

  const close = useCallback(() => {
    if (!openRef.current) return;
    openRef.current = false;
    restoreFocus.current = true;
    setShown(false);
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    exitTimer.current = window.setTimeout(() => setMounted(false), reduced ? 0 : 160);
  }, []);

  return { section, setSection, generation, shown, mounted, openRef, open, close };
}
