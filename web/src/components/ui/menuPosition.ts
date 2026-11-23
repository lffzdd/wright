export type MenuPlacement = "auto" | "above" | "below";

type MenuAnchor = { left: number; right: number; top: number; bottom: number };

const GAP = 6;
const EDGE = 8;

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), max);
}

/** Position a Loom-style `.menu` next to a trigger rect (composer menus prefer `above`). */
export function placeMenu(
  anchor: MenuAnchor,
  size: { width: number; height: number },
  align: "start" | "end",
  placement: MenuPlacement,
): { left: number; top: number } {
  const left = clamp(
    align === "end" ? anchor.right - size.width : anchor.left,
    EDGE,
    Math.max(EDGE, window.innerWidth - size.width - EDGE),
  );
  const below = anchor.bottom + GAP;
  const above = anchor.top - size.height - GAP;
  const fitsBelow = below + size.height <= window.innerHeight - EDGE;
  const fitsAbove = above >= EDGE;

  if (placement === "above") {
    if (fitsAbove || !fitsBelow) return { left, top: Math.max(EDGE, above) };
    return { left, top: below };
  }
  if (placement === "below") {
    if (fitsBelow || !fitsAbove) return { left, top: Math.max(EDGE, below) };
    return { left, top: above };
  }
  return { left, top: fitsBelow ? below : Math.max(EDGE, above) };
}
