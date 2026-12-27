import { CaretLeft, CaretRight, X } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { Icon } from "./Icon";
import { trapTabKey } from "./keyboard";

export type LightboxImage = {
  src: string;
  filename: string;
};

/** Full-size in-app viewer for images attached to a message, with keyboard navigation. */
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
    }}
  >
    <div className="lightbox-head">
      <span className="lightbox-name" title={current.filename}>{current.filename}</span>
      {many && <span className="lightbox-count">{index + 1} / {images.length}</span>}
      <a className="icon-button lightbox-action" href={current.src} target="_blank" rel="noopener noreferrer"
        aria-label={tr("web.tool.image_open")} title={tr("web.tool.image_open")}>
        <Icon name="external" size={16} />
      </a>
      <button ref={closeRef} type="button" className="icon-button lightbox-action" onClick={onClose}
        aria-label={tr("web.close")} title={tr("web.close")}>
        <X size={16} />
      </button>
    </div>
    <div className="lightbox-stage" onPointerDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      {many && <button type="button" className="icon-button lightbox-nav prev" onClick={() => step(-1)}
        aria-label={tr("web.lightbox.prev")} title={tr("web.lightbox.prev")}>
        <CaretLeft size={20} />
      </button>}
      <img className="lightbox-img" src={current.src} alt={current.filename} />
      {many && <button type="button" className="icon-button lightbox-nav next" onClick={() => step(1)}
        aria-label={tr("web.lightbox.next")} title={tr("web.lightbox.next")}>
        <CaretRight size={20} />
      </button>}
    </div>
  </div>;
  return createPortal(node, document.body);
}
