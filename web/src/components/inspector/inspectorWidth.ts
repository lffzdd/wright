// Kept in step with INSPECTOR_WIDTH_RANGE in interfaces/web/routes.py.
// 800 is about viewport-640 on a 1440 laptop, matching the restored harness cap.
export const INSPECTOR_WIDTH_MIN = 280;
export const INSPECTOR_WIDTH_MAX = 800;
export const INSPECTOR_WIDTH_DEFAULT_WIDE = 440;
export const INSPECTOR_WIDTH_DEFAULT_COMPACT = 300;
export const INSPECTOR_WIDTH_BREAKPOINT = 1280;
/** What the conversation keeps beside the docked panels: enough for prose, a diff line and the composer. */
export const CONVERSATION_WIDTH_MIN = 480;

export function defaultInspectorWidth(viewportWidth = typeof window !== "undefined" ? window.innerWidth : INSPECTOR_WIDTH_BREAKPOINT + 1): number {
  return viewportWidth <= INSPECTOR_WIDTH_BREAKPOINT ? INSPECTOR_WIDTH_DEFAULT_COMPACT : INSPECTOR_WIDTH_DEFAULT_WIDE;
}

export function clampInspectorWidth(width: number, viewportWidth = typeof window !== "undefined" ? window.innerWidth : INSPECTOR_WIDTH_BREAKPOINT + 1): number {
  const max = Math.min(INSPECTOR_WIDTH_MAX, Math.round(viewportWidth * 0.45));
  return Math.min(max, Math.max(INSPECTOR_WIDTH_MIN, Math.round(width)));
}

/** The width to show in this window. The chosen one may come from a larger window and is kept for it. */
export function fitInspectorWidth(width: number, viewportWidth: number, sidebarWidth: number): number {
  return Math.max(INSPECTOR_WIDTH_MIN, Math.min(width, viewportWidth - sidebarWidth - CONVERSATION_WIDTH_MIN));
}

export function parseInspectorWidth(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  const rounded = Math.round(value);
  if (rounded < INSPECTOR_WIDTH_MIN || rounded > INSPECTOR_WIDTH_MAX) return null;
  return rounded;
}
