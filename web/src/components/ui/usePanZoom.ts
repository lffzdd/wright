import { useEffect, useRef, useState, type PointerEvent } from "react";

const MIN = 0.5;
const MAX = 8;
const STEP = 1.25;
type View = { scale: number; x: number; y: number };
const FIT: View = { scale: 1, x: 0, y: 0 };

/** The view after zooming by `factor` with the point (`x`, `y`), measured from the middle, staying in place. */
export function zoomAt(view: View, factor: number, x = 0, y = 0): View {
  const scale = Math.min(MAX, Math.max(MIN, view.scale * factor));
  const by = scale / view.scale;
  return { scale, x: x - (x - view.x) * by, y: y - (y - view.y) * by };
}

/** Wheel or pinch to zoom at the pointer, drag to move, double click to go in and back. */
export function usePanZoom(subject: string) {
  const stage = useRef<HTMLDivElement>(null);
  const [view, setView] = useState(FIT);
  const [dragging, setDragging] = useState(false);
  const last = useRef({ x: 0, y: 0 });
  useEffect(() => { setView(FIT); }, [subject]);
  useEffect(() => {
    const node = stage.current;
    if (!node) return;
    // React listens to the wheel passively, which could not keep the page from zooming along.
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const box = node.getBoundingClientRect();
      const x = event.clientX - box.left - box.width / 2;
      const y = event.clientY - box.top - box.height / 2;
      const speed = event.ctrlKey ? 0.01 : 0.002;
      const pixels = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
      setView((now) => zoomAt(now, Math.exp(-pixels * speed), x, y));
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => node.removeEventListener("wheel", onWheel);
  }, []);
  const zoom = (factor: number) => setView((now) => zoomAt(now, factor));
  return {
    stage, view, dragging, changed: view !== FIT,
    zoomIn: () => zoom(STEP), zoomOut: () => zoom(1 / STEP), fit: () => setView(FIT),
    picture: {
      onPointerDown: (event: PointerEvent<HTMLElement>) => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        last.current = { x: event.clientX, y: event.clientY };
        setDragging(true);
      },
      onPointerMove: (event: PointerEvent<HTMLElement>) => {
        if (!dragging) return;
        const dx = event.clientX - last.current.x, dy = event.clientY - last.current.y;
        last.current = { x: event.clientX, y: event.clientY };
        setView((now) => ({ ...now, x: now.x + dx, y: now.y + dy }));
      },
      onPointerUp: () => setDragging(false),
      onPointerCancel: () => setDragging(false),
      onDoubleClick: () => setView((now) => (now === FIT ? zoomAt(FIT, 2) : FIT)),
    },
  };
}
