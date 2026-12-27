import { ArrowsIn, CaretLeft, CaretRight, DownloadSimple, MagnifyingGlassMinus, MagnifyingGlassPlus, X } from "@phosphor-icons/react";
import { useEffect, useRef, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { Icon } from "./Icon";
import { trapTabKey } from "./keyboard";
import { usePanZoom } from "./usePanZoom";

export type LightboxImage = {
  src: string;
  filename: string;
  /** A drawing made on this page: it is saved under this name, and laid on paper of the page's theme. */
  saveAs?: string;
};

/** Full-size in-app viewer for pictures and diagrams: zoom, move, and step through them. */
export function ImageLightbox({ images, index, onIndex, onClose }: {
  images: LightboxImage[];
  index: number;
  onIndex: (next: number) => void;
  onClose: () => void;
}) {
  const tr = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const current = images[index];
  const many = images.length > 1;
  const pan = usePanZoom(current?.src ?? "");
  const step = (delta: number) => onIndex((index + delta + images.length) % images.length);

  useEffect(() => {
    const previous = document.activeElement;
    closeRef.current?.focus();
    return () => {
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, []);

  if (!current) return null;
  const node = <div
    ref={dialogRef}
    className="lightbox-backdrop"
    role="dialog"
    aria-modal="true"
    aria-label={current.filename}
    onPointerDown={(event) => { if (event.target === event.currentTarget) onClose(); }}
    onKeyDown={(event) => {
      trapTabKey(dialogRef.current, event);
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(); }
      else if (many && event.key === "ArrowLeft") { event.preventDefault(); step(-1); }
      else if (many && event.key === "ArrowRight") { event.preventDefault(); step(1); }
      else if (event.metaKey || event.ctrlKey || event.altKey) return;
      else if (event.key === "+" || event.key === "=") { event.preventDefault(); pan.zoomIn(); }
      else if (event.key === "-") { event.preventDefault(); pan.zoomOut(); }
      else if (event.key === "0") { event.preventDefault(); pan.fit(); }
    }}
  >
    <div className="lightbox-head">
      <span className="lightbox-name" title={current.filename}>{current.filename}</span>
      {many && <span className="lightbox-count">{index + 1} / {images.length}</span>}
      <button type="button" className="icon-button lightbox-action" onClick={pan.zoomOut}
        aria-label={tr("web.lightbox.zoom_out")} title={`${tr("web.lightbox.zoom_out")} (-)`}>
        <MagnifyingGlassMinus size={16} />
      </button>
      <span className="lightbox-count">{Math.round(pan.view.scale * 100)}%</span>
      <button type="button" className="icon-button lightbox-action" onClick={pan.zoomIn}
        aria-label={tr("web.lightbox.zoom_in")} title={`${tr("web.lightbox.zoom_in")} (+)`}>
        <MagnifyingGlassPlus size={16} />
      </button>
      <button type="button" className="icon-button lightbox-action" onClick={pan.fit} disabled={!pan.changed}
        aria-label={tr("web.lightbox.fit")} title={`${tr("web.lightbox.fit")} (0)`}>
        <ArrowsIn size={16} />
      </button>
      {current.saveAs
        ? <a className="icon-button lightbox-action" href={current.src} download={current.saveAs}
          aria-label={tr("web.lightbox.save")} title={tr("web.lightbox.save")}><DownloadSimple size={16} /></a>
        : <a className="icon-button lightbox-action" href={current.src} target="_blank" rel="noopener noreferrer"
          aria-label={tr("web.tool.image_open")} title={tr("web.tool.image_open")}>
          <Icon name="external" size={16} />
        </a>}
      <button ref={closeRef} type="button" className="icon-button lightbox-action" onClick={onClose}
        aria-label={tr("web.close")} title={tr("web.close")}>
        <X size={16} />
      </button>
    </div>
    <div ref={pan.stage} className="lightbox-stage" onPointerDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      {many && <button type="button" className="icon-button lightbox-nav prev" onClick={() => step(-1)}
        aria-label={tr("web.lightbox.prev")} title={tr("web.lightbox.prev")}>
        <CaretLeft size={20} />
      </button>}
      <img src={current.src} alt={current.filename} draggable={false} {...pan.picture}
        className={`lightbox-img${current.saveAs ? " paper" : ""}${pan.dragging ? " dragging" : ""}`}
        style={{ "--x": `${pan.view.x}px`, "--y": `${pan.view.y}px`, "--scale": pan.view.scale } as CSSProperties} />
      {many && <button type="button" className="icon-button lightbox-nav next" onClick={() => step(1)}
        aria-label={tr("web.lightbox.next")} title={tr("web.lightbox.next")}>
        <CaretRight size={20} />
      </button>}
    </div>
  </div>;
  return createPortal(node, document.body);
}
