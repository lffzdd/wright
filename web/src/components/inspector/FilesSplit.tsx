import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { useT } from "../../i18n";

/** At this panel width or more the tree sits beside the file; narrower, it sits above it. */
export const FILES_SIDE_MIN_WIDTH = 620;

type Orientation = "side" | "stack";
type Limits = { key: string; fallback: number; min: number; max: number; step: number };

// Side by side the tree keeps a width in pixels; stacked it keeps a share of the height.
const LIMITS: Record<Orientation, Limits> = {
  side: { key: "wright.files.split.side", fallback: 240, min: 160, max: 420, step: 16 },
  stack: { key: "wright.files.split.stack", fallback: 0.35, min: 0.15, max: 0.7, step: 0.05 },
};
const clamp = (value: number, { min, max }: Limits) => Math.min(max, Math.max(min, value));
const readSize = (limits: Limits) => {
  try {
    const value = Number(localStorage.getItem(limits.key));
    return value ? clamp(value, limits) : limits.fallback;
  } catch { return limits.fallback; }
};
const writeSize = (limits: Limits, value: number) => {
  try { localStorage.setItem(limits.key, String(value)); } catch { /* storage unavailable */ }
};
const KEY_STEP: Record<Orientation, Record<string, number>> = {
  side: { ArrowLeft: -1, ArrowRight: 1 },
  stack: { ArrowUp: -1, ArrowDown: 1 },
};

/**
 * The file browser with the open file beside it, or under it when the panel is narrow,
 * so the tree stays in view while a file is read. With no file open the browser fills the panel.
 */
export function FilesSplit({ browser, file }: { browser: ReactNode; file?: ReactNode }) {
  const tr = useT();
  const ref = useRef<HTMLDivElement>(null);
  const [orientation, setOrientation] = useState<Orientation>("side");
  const [sizes, setSizes] = useState(() => ({ side: readSize(LIMITS.side), stack: readSize(LIMITS.stack) }));
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      setOrientation(entry.contentRect.width >= FILES_SIDE_MIN_WIDTH ? "side" : "stack");
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const limits = LIMITS[orientation];
  const size = sizes[orientation];
  const resize = (value: number, save: boolean) => {
    const next = clamp(value, limits);
    setSizes((current) => ({ ...current, [orientation]: next }));
    if (save) writeSize(limits, next);
  };
  const cleanupDrag = useRef<(() => void) | null>(null);
  useEffect(() => () => { cleanupDrag.current?.(); }, []);
  const drag = (event: PointerEvent<HTMLDivElement>) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box || event.button !== 0) return;
    event.preventDefault();
    cleanupDrag.current?.();
    const at = (move: { clientX: number; clientY: number }) => (orientation === "side"
      ? move.clientX - box.left : (move.clientY - box.top) / Math.max(1, box.height));
    let last = size;
    const bodyClass = `files-split-resizing-${orientation}`;
    const onMove = (move: globalThis.PointerEvent) => { last = at(move); resize(last, false); };
    const clean = () => {
      document.body.classList.remove(bodyClass);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      cleanupDrag.current = null;
    };
    const onUp = () => {
      resize(last, true);
      clean();
    };
    cleanupDrag.current = clean;
    document.body.classList.add(bodyClass);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const direction = KEY_STEP[orientation][event.key];
    if (direction === undefined) return;
    event.preventDefault();
    resize(size + direction * limits.step, true);
  };

  const share = orientation === "side" ? `${size}px` : `${size * 100}%`;
  const percent = orientation === "side" ? size : Math.round(size * 100);
  return <div ref={ref} className={`files-split ${orientation}${file ? " has-file" : ""}`}
    style={{ "--files-split-size": share } as CSSProperties}>
    <div className="files-split-browser">{browser}</div>
    {file && <div className="files-split-grip" role="separator" tabIndex={0} aria-label={tr("web.files.split_resize")}
      aria-orientation={orientation === "side" ? "vertical" : "horizontal"}
      aria-valuemin={orientation === "side" ? limits.min : limits.min * 100}
      aria-valuemax={orientation === "side" ? limits.max : limits.max * 100} aria-valuenow={percent}
      onPointerDown={drag} onKeyDown={onKey} onDoubleClick={() => resize(limits.fallback, true)} />}
    {file && <div className="files-split-file">{file}</div>}
  </div>;
}
