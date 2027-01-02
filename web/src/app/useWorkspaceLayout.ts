import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api } from "../api";
import { clampInspectorWidth, defaultInspectorWidth, fitInspectorWidth, parseInspectorWidth } from "../components/inspector/inspectorWidth";
import type { ShownTabs } from "../components/inspector/useInspectorTabs";
import { clampSidebarWidth, parseSidebarWidth, SIDEBAR_WIDTH_DEFAULT } from "../components/session/sidebarWidth";

const SIDEBAR_COMPACT_QUERY = "(max-width: 1024px)";
const INSPECTOR_COMPACT_QUERY = "(max-width: 860px)";

function onResize(changed: () => void) {
  window.addEventListener("resize", changed);
  return () => window.removeEventListener("resize", changed);
}

export type LayoutPreferences = {
  inspector_open: boolean;
  inspector_width: number | null;
  sidebar_open?: boolean;
  sidebar_rows?: string[] | null;
  sidebar_width?: number | null;
};

/**
 * Which side panels are shown and how wide. On wide screens (>1024px) the session list
 * is docked and can be folded away (sidebarOpen); below that it is a drawer (railOpen).
 * The inspector stays docked side-by-side down to 861px (since the sidebar is already a
 * drawer there) and switches to an overlay drawer at <=860px (inspectorCompact).
 */
export function useWorkspaceLayout() {
  const [railOpen, setRailOpen] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [inspectorTabs, setInspectorTabs] = useState<ShownTabs>({ tab: "task", beside: [], columns: false });
  const showInspectorTabs = useCallback((shown: ShownTabs) => setInspectorTabs(
    (current) => (current.tab === shown.tab && current.columns === shown.columns && current.owner === shown.owner
      && current.beside.join("\n") === shown.beside.join("\n") ? current : shown),
  ), []);
  const [inspectorWidth, setInspectorWidth] = useState(() => defaultInspectorWidth());
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [sidebarWidth, setSidebarWidth] = useState(SIDEBAR_WIDTH_DEFAULT);
  const [sidebarRows, setSidebarRows] = useState<string[] | null>(null);
  const sidebarOpenRef = useRef(sidebarOpen);
  sidebarOpenRef.current = sidebarOpen;
  const [narrowInspector, setNarrowInspector] = useState(false);
  const [compactViewport, setCompactViewport] = useState(
    () => window.matchMedia?.(SIDEBAR_COMPACT_QUERY).matches ?? false,
  );
  const [inspectorCompact, setInspectorCompact] = useState(
    () => window.matchMedia?.(INSPECTOR_COMPACT_QUERY).matches ?? false,
  );
  const visibility = useRef({
    open: inspectorOpen, narrow: narrowInspector, compact: compactViewport, inspectorCompact,
  });
  visibility.current = { open: inspectorOpen, narrow: narrowInspector, compact: compactViewport, inspectorCompact };

  useEffect(() => {
    const sidebarMedia = window.matchMedia?.(SIDEBAR_COMPACT_QUERY);
    const inspectorMedia = window.matchMedia?.(INSPECTOR_COMPACT_QUERY);
    const onSidebar = () => { setCompactViewport(sidebarMedia?.matches ?? false); };
    const onInspector = () => { setInspectorCompact(inspectorMedia?.matches ?? false); setNarrowInspector(false); };
    sidebarMedia?.addEventListener("change", onSidebar);
    inspectorMedia?.addEventListener("change", onInspector);
    return () => {
      sidebarMedia?.removeEventListener("change", onSidebar);
      inspectorMedia?.removeEventListener("change", onInspector);
    };
  }, []);

  const closeInspector = useCallback(() => {
    setNarrowInspector(false);
    if (!visibility.current.inspectorCompact) {
      setInspectorOpen(false);
      api.setPreference({ inspector_open: false }).catch(() => undefined);
    }
  }, []);
  const openInspector = useCallback(() => {
    setInspectorOpen(true);
    setNarrowInspector(true);
    setRailOpen(false);
    api.setPreference({ inspector_open: true }).catch(() => undefined);
  }, []);
  const toggleInspector = useCallback(() => {
    const current = visibility.current;
    if (current.inspectorCompact ? current.open && current.narrow : current.open) closeInspector();
    else openInspector();
  }, [closeInspector, openInspector]);
  const toggleRail = useCallback(() => {
    if (visibility.current.inspectorCompact) setNarrowInspector(false);
    if (visibility.current.compact) {
      setRailOpen((prev) => !prev);
      return;
    }
    const next = !sidebarOpenRef.current;
    setSidebarOpen(next);
    api.setPreference({ sidebar_open: next }).catch(() => undefined);
  }, []);
  const chooseSidebarRows = useCallback((rows: string[]) => {
    setSidebarRows(rows);
    api.setPreference({ sidebar_rows: rows }).catch(() => undefined);
  }, []);
  const commitSidebarWidth = useCallback((width: number) => {
    const next = clampSidebarWidth(width);
    setSidebarWidth(next);
    api.setPreference({ sidebar_width: next }).catch(() => undefined);
  }, []);
  const commitInspectorWidth = useCallback((width: number) => {
    const next = clampInspectorWidth(width);
    setInspectorWidth(next);
    api.setPreference({ inspector_width: next }).catch(() => undefined);
  }, []);
  /** Restores open panels and widths from saved preferences. */
  const applyPreferences = useCallback((prefs: LayoutPreferences) => {
    setInspectorOpen(prefs.inspector_open);
    setInspectorWidth(parseInspectorWidth(prefs.inspector_width) ?? defaultInspectorWidth());
    setSidebarOpen(prefs.sidebar_open ?? true);
    setSidebarRows(prefs.sidebar_rows ?? null);
    setSidebarWidth(parseSidebarWidth(prefs.sidebar_width) ?? SIDEBAR_WIDTH_DEFAULT);
  }, []);

  // Saved widths may come from a larger window: show what leaves room for the conversation, keep what was chosen.
  const viewportWidth = useSyncExternalStore(onResize, () => window.innerWidth);
  const shownSidebar = Math.min(sidebarWidth, clampSidebarWidth(sidebarWidth, viewportWidth));
  const sidebarOffset = !compactViewport && sidebarOpen ? shownSidebar : 0;
  const shownInspector = inspectorCompact ? inspectorWidth
    : fitInspectorWidth(inspectorWidth, viewportWidth, sidebarOffset);

  const inspectorView = { ...inspectorTabs, onTab: showInspectorTabs };

  // On a narrow screen it is there only once it was asked for.
  const inspectorShown = inspectorOpen && (narrowInspector || !inspectorCompact);

  return {
    railOpen, setRailOpen,
    sidebarOpen, setSidebarOpen, sidebarRows, chooseSidebarRows,
    sidebarWidth: shownSidebar, setSidebarWidth, commitSidebarWidth, toggleRail,
    inspectorOpen, setInspectorOpen, inspectorWidth: shownInspector, setInspectorWidth, commitInspectorWidth,
    inspectorView, inspectorShown,
    narrowInspector, setNarrowInspector, compactViewport, inspectorCompact, visibility,
    openInspector, closeInspector, toggleInspector, applyPreferences,
  };
}

/** Sends the message as if its button was pressed, with what was just added to it. */
export function sendComposer() {
  requestAnimationFrame(() => document.querySelector<HTMLFormElement>("form.composer")?.requestSubmit());
}

/** Where a message is written, in the page or in a part of it. */
export const MESSAGE_BOX = ".composer [role=textbox]";

/** Moves the cursor to the message box once the view has changed. On a phone that also brings up the keyboard. */
export function focusComposer() {
  requestAnimationFrame(() => document.querySelector<HTMLElement>(MESSAGE_BOX)?.focus());
}
