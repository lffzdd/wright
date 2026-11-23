import { useLayoutEffect, useState, type RefObject } from "react";

/** Keep a fixed overlay aligned with the composer while layout scrolls or the inspector resizes. */
export function useFloatingAnchor(active: boolean, node: RefObject<HTMLElement | null>) {
  const [rect, setRect] = useState<DOMRect | null>(null);
  useLayoutEffect(() => {
    if (!active) {
      setRect(null);
      return;
    }
    const el = node.current;
    if (!el) return;
    const sync = () => setRect(el.getBoundingClientRect());
    sync();
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(sync) : null;
    ro?.observe(el);
    window.addEventListener("resize", sync);
    window.addEventListener("scroll", sync, true);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", sync);
      window.removeEventListener("scroll", sync, true);
    };
  }, [active, node]);
  return rect;
}