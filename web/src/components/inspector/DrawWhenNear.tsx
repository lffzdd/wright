import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";

/** How far outside the visible part something is already drawn, so scrolling seldom meets an empty place. */
const AHEAD = "1000px 0px";

function scrollerOf(element: HTMLElement): HTMLElement | null {
  for (let parent = element.parentElement; parent; parent = parent.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(parent).overflowY)) return parent;
  }
  return null;
}

/**
 * Draws a long part of a scrolled list once it is about to come into view, and keeps it from then on. Until then a
 * place of about `lines` lines stands for it, so what follows does not jump.
 */
export function DrawWhenNear({ lines, now = false, children }: {
  lines: number;
  /** Needed at once, wherever it is. */
  now?: boolean;
  children: ReactNode;
}) {
  const [near, setNear] = useState(now || typeof IntersectionObserver === "undefined");
  if (now && !near) setNear(true);
  const place = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = place.current;
    if (near || !element) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) setNear(true);
    }, { root: scrollerOf(element), rootMargin: AHEAD });
    observer.observe(element);
    return () => observer.disconnect();
  }, [near]);
  if (near) return children;
  return <div ref={place} className="draw-when-near" style={{ "--lines": lines } as CSSProperties} aria-hidden="true" />;
}
