import { useState, type MouseEvent } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Attachment } from "../../types";
import { ImageLightbox } from "../ui/ImageLightbox";

/** The pictures sent with a message, small; plain click opens the in-app viewer, modified click opens a tab. */
export function MessageImages({ images, sessionId }: { images: Attachment[]; sessionId: string }) {
  const tr = useT();
  const [missing, setMissing] = useState<string[]>([]);
  const [viewerIndex, setViewerIndex] = useState<number | null>(null);
  const viewable = images
    .filter((image) => !missing.includes(image.id))
    .map((image) => ({ id: image.id, src: api.attachmentUrl(sessionId, image.id), filename: image.filename }));
  const onOpen = (id: string) => (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
    const idx = viewable.findIndex((item) => item.id === id);
    if (idx < 0) return;
    event.preventDefault();
    setViewerIndex(idx);
  };
  return <div className="msg-images">
    {images.map((image) => missing.includes(image.id)
      ? <p key={image.id} className="empty-small">{tr("web.tool.image_missing", { name: image.filename })}</p>
      : <a key={image.id} className="msg-image-btn" href={api.attachmentUrl(sessionId, image.id)}
          target="_blank" rel="noopener noreferrer" onClick={onOpen(image.id)}
          title={`${image.filename} · ${tr("web.tool.image_open")}`}>
          <img src={api.attachmentThumbnailUrl(sessionId, image.id)} alt={image.filename}
            onError={() => setMissing((ids) => [...ids, image.id])} />
        </a>)}
    {viewerIndex !== null && <ImageLightbox images={viewable} index={viewerIndex}
      onIndex={setViewerIndex} onClose={() => setViewerIndex(null)} />}
  </div>;
}
