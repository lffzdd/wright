import { useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Attachment } from "../../types";

/** The pictures sent with a message, small; each opens in full size in a new tab. */
export function MessageImages({ images, sessionId }: { images: Attachment[]; sessionId: string }) {
  const tr = useT();
  const [missing, setMissing] = useState<string[]>([]);
  return <div className="msg-images">
    {images.map((image) => missing.includes(image.id)
      ? <p key={image.id} className="empty-small">{tr("web.tool.image_missing", { name: image.filename })}</p>
      : <a key={image.id} href={api.attachmentUrl(sessionId, image.id)} target="_blank" rel="noopener noreferrer"
          title={`${image.filename} · ${tr("web.tool.image_open")}`}>
          <img src={api.attachmentThumbnailUrl(sessionId, image.id)} alt={image.filename}
            onError={() => setMissing((ids) => [...ids, image.id])} />
        </a>)}
  </div>;
}
