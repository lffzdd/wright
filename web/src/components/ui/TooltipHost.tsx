import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const SHOW_DELAY_MS = 260;
const WARM_WINDOW_MS = 400;
const EDGE_MARGIN = 8;
const GAP = 7;

type TipState = {
  target: HTMLElement;
  text: string;
  prefer: "top" | "bottom";
};

function findTipTarget(node: EventTarget | null): HTMLElement | null {
  if (!(node instanceof Element)) return null;
  const el = node.closest<HTMLElement>("[data-tip]");
  if (!el || el.getAttribute("aria-expanded") === "true") return null;
  return el.getAttribute("data-tip")?.trim() ? el : null;
}

/**
 * Portaled tooltip host for `[data-tip]` elements so icon toolbars inside
 * `overflow: hidden` headers never clip and edge buttons clamp inside the viewport.
 */
export function TooltipHost() {
  const [tip, setTip] = useState<TipState | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number; ready: boolean }>({ left: 0, top: 0, ready: false });
  const boxRef = useRef<HTMLDivElement>(null);
  const showTimer = useRef<number | null>(null);
  const lastHiddenAt = useRef(0);
  const activeTarget = useRef<HTMLElement | null>(null);

  useEffect(() => {
    document.documentElement.dataset.tipHost = "1";
    const clearTimer = () => {
      if (showTimer.current !== null) {
        window.clearTimeout(showTimer.current);
        showTimer.current = null;
      }
    };
    const restoreTitle = (el: HTMLElement | null) => {
      if (!el || el.dataset.tipSavedTitle === undefined) return;
      el.setAttribute("title", el.dataset.tipSavedTitle);
      delete el.dataset.tipSavedTitle;
    };
    const hide = () => {
      clearTimer();
      restoreTitle(activeTarget.current);
      if (activeTarget.current) lastHiddenAt.current = Date.now();
      activeTarget.current = null;
      setTip(null);
    };
    const show = (target: HTMLElement, immediate: boolean) => {
      const text = target.getAttribute("data-tip")?.trim();
      if (!text || target.getAttribute("aria-expanded") === "true") { hide(); return; }
      const prefer = target.getAttribute("data-tip-pos") === "bottom" ? "bottom" : "top";
      clearTimer();
      restoreTitle(activeTarget.current);
      // Suppress native browser tooltip while hovered so it never duplicates the portaled tip.
      const nativeTitle = target.getAttribute("title");
      if (nativeTitle !== null) {
        target.dataset.tipSavedTitle = nativeTitle;
        target.removeAttribute("title");
      }
      activeTarget.current = target;
      const commit = () => {
        if (!target.isConnected || target.getAttribute("aria-expanded") === "true") { hide(); return; }
        const fresh = target.getAttribute("data-tip")?.trim();
        if (!fresh) { hide(); return; }
        setTip({ target, text: fresh, prefer });
      };
      const delay = immediate || Date.now() - lastHiddenAt.current < WARM_WINDOW_MS ? 0 : SHOW_DELAY_MS;
      if (delay === 0) commit();
      else showTimer.current = window.setTimeout(commit, delay);
    };
    const onPointerOver = (event: PointerEvent) => {
      if (event.pointerType === "touch") return;
      const target = findTipTarget(event.target);
      if (!target) return;
      if (target === activeTarget.current) return;
      show(target, false);
    };
    const onPointerOut = (event: PointerEvent) => {
      const current = activeTarget.current;
      if (!current) return;
      const related = event.relatedTarget;
      if (related instanceof Node && current.contains(related)) return;
      hide();
    };
    const onFocusIn = (event: FocusEvent) => {
      const target = findTipTarget(event.target);
      if (!target || !target.matches(":focus-visible")) return;
      show(target, true);
    };
    // A "?" has nothing else to do, and a finger cannot hover.
    const onClick = (event: MouseEvent) => {
      const target = findTipTarget(event.target);
      if (target?.hasAttribute("data-tip-click")) show(target, true);
    };
    const onFocusOut = (event: FocusEvent) => {
      if (activeTarget.current && event.target === activeTarget.current) hide();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") hide();
    };
    document.addEventListener("pointerover", onPointerOver, true);
    document.addEventListener("pointerout", onPointerOut, true);
    document.addEventListener("pointerdown", hide, true);
    document.addEventListener("click", onClick, true);
    document.addEventListener("focusin", onFocusIn, true);
    document.addEventListener("focusout", onFocusOut, true);
    document.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      clearTimer();
      delete document.documentElement.dataset.tipHost;
      document.removeEventListener("pointerover", onPointerOver, true);
      document.removeEventListener("pointerout", onPointerOut, true);
      document.removeEventListener("pointerdown", hide, true);
      document.removeEventListener("click", onClick, true);
      document.removeEventListener("focusin", onFocusIn, true);
      document.removeEventListener("focusout", onFocusOut, true);
      document.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, []);

  // Re-read text if a hovered button changes its label (e.g. Copy -> Copied).
  useEffect(() => {
    if (!tip) return;
    const observer = new MutationObserver(() => {
      const next = tip.target.getAttribute("data-tip")?.trim();
      if (!next || tip.target.getAttribute("aria-expanded") === "true") setTip(null);
      else if (next !== tip.text) setTip({ ...tip, text: next });
    });
    observer.observe(tip.target, { attributes: true, attributeFilter: ["data-tip", "aria-expanded"] });
    return () => observer.disconnect();
  }, [tip]);

  useLayoutEffect(() => {
    if (!tip || !boxRef.current) return;
    const rect = tip.target.getBoundingClientRect();
    const tipRect = boxRef.current.getBoundingClientRect();
    const placeBelow = tip.prefer === "bottom" || rect.top - tipRect.height - GAP < EDGE_MARGIN;
    const top = placeBelow
      ? Math.min(window.innerHeight - tipRect.height - EDGE_MARGIN, rect.bottom + GAP)
      : Math.max(EDGE_MARGIN, rect.top - tipRect.height - GAP);
    const idealLeft = rect.left + rect.width / 2 - tipRect.width / 2;
    const left = Math.max(EDGE_MARGIN, Math.min(window.innerWidth - tipRect.width - EDGE_MARGIN, idealLeft));
    setPos({ left: Math.round(left), top: Math.round(top), ready: true });
  }, [tip]);

  if (!tip) return null;
  return createPortal(
    <div ref={boxRef} className="ui-tooltip" role="tooltip"
      style={{ left: pos.left, top: pos.top, opacity: pos.ready ? 1 : 0 }}>
      {tip.text}
    </div>,
    document.body,
  );
}
