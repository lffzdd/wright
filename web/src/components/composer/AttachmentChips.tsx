import { Quotes, X } from "@phosphor-icons/react";
import { useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { Attachment } from "../../types";
import { RevealQuoteContext } from "../quote/quoteContext";
import { shownMark, type Quote } from "../quote/quotes";
import type { Draft } from "./draft";
import { MarkChip } from "./MarkChip";

type UpdateDraft = (sessionId: string, patch: (current: Draft) => Draft) => void;

function Chip({ name, title, className = "", onRemove, children }: {
  name: string; title?: string; className?: string; onRemove: () => void; children: ReactNode;
}) {
  const tr = useT();
  return <span className={`chip ${className}`.trim()} title={title}>
    {children}
    <button type="button" aria-label={tr("web.remove", { name })} onClick={onRemove}><X size={10} /></button>
  </span>;
}

/** A picture that is not uploaded yet, read from the disk. */
function LocalPicture({ file }: { file: File }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const made = URL.createObjectURL(file);
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [file]);
  return url ? <img src={url} alt="" /> : null;
}

export function hasAttachments(draft: Draft): boolean {
  return Boolean(draft.attachments.length || draft.documents?.length || draft.references?.length
    || draft.localFiles?.length || draft.quotes?.length || draft.command);
}

/** What goes along with the message being written; pictures show as themselves. */
export function AttachmentChips({ sessionId, draft, updateDraft }: {
  sessionId: string; draft: Draft; updateDraft: UpdateDraft;
}) {
  const tr = useT();
  const reveal = useContext(RevealQuoteContext);
  const change = (patch: (current: Draft) => Partial<Draft>) => (
    updateDraft(sessionId, (current) => ({ ...current, ...patch(current) }))
  );
  const removeUploaded = async ({ id }: Attachment) => {
    try {
      await api.deleteAttachment(sessionId, id);
      change((current) => ({ attachments: current.attachments.filter((item) => item.id !== id) }));
    } catch (error) { change(() => ({ reason: String(error) })); }
  };
  if (!hasAttachments(draft)) return null;
  const marks = draft.quotes?.filter((quote) => quote.from === "page") ?? [];
  const ofMark = (name: string) => marks.some((mark) => mark.image === name);
  const uploadedOf = (mark: Quote) => draft.attachments.find((item) => item.id === mark.image);
  const pictureOf = (mark: Quote) => {
    const uploaded = uploadedOf(mark);
    if (uploaded) return <img src={api.attachmentThumbnailUrl(sessionId, uploaded.id)} alt="" />;
    const local = draft.localFiles?.find((item) => item.name === mark.image);
    return local && <LocalPicture file={local.file} />;
  };
  const removeMark = (mark: Quote) => {
    change((current) => ({
      quotes: current.quotes?.filter((item) => item !== mark),
      localFiles: current.localFiles?.filter((item) => item.name !== mark.image),
    }));
    const uploaded = uploadedOf(mark);
    if (uploaded) void removeUploaded(uploaded);
  };
  return <div className="attachments chips">
    {marks.map((mark, index) => {
      const picture = pictureOf(mark);
      return <Chip key={mark.mark ?? mark.text} className={`mark-chip${picture ? " att picture" : ""}`}
        name={mark.label ?? ""} title={shownMark(mark)} onRemove={() => removeMark(mark)}>
        <MarkChip mark={mark} number={index + 1} picture={picture} />
      </Chip>;
    })}
    {draft.quotes?.filter((quote) => quote.from !== "page").map((quote) => <Chip key={`${quote.from}:${quote.at}:${quote.nth}:${quote.text}`} className="quote-chip"
      name={tr("web.quote.one")} title={quote.text}
      onRemove={() => change((current) => ({ quotes: current.quotes?.filter((item) => item !== quote) }))}>
      <button type="button" className="quote-open" disabled={!reveal} data-tip={tr(`web.quote.show_${quote.from}`)}
        aria-label={`${tr(`web.quote.show_${quote.from}`)}: ${quote.text}`} onClick={() => reveal?.(quote)}>
        <Quotes size={12} weight="fill" aria-hidden="true" /><span>{quote.text}</span>
      </button>
    </Chip>)}
    {draft.attachments.filter(({ id }) => !ofMark(id)).map((image) => <Chip key={image.id} className="att picture" name={image.filename}
      title={image.filename} onRemove={() => { removeUploaded(image); }}>
      <img src={api.attachmentThumbnailUrl(sessionId, image.id)} alt="" />
      <span>{image.filename}</span>
    </Chip>)}
    {draft.documents?.map(({ id, filename }) => <Chip key={id} name={filename}
      onRemove={() => change((current) => ({ documents: current.documents?.filter((item) => item.id !== id) }))}>
      {filename}
    </Chip>)}
    {draft.references?.map(({ path, name }) => <Chip key={path} className="reference-chip" name={name}
      title={tr("web.capture_hint")}
      onRemove={() => change((current) => ({ references: current.references?.filter((item) => item.path !== path) }))}>
      <span className="chip-marker">@</span>{path}
    </Chip>)}
    {draft.localFiles?.map((local, index) => !ofMark(local.name) && <Chip key={`${local.name}-${index}`} className={local.image ? "att picture" : ""}
      name={local.name} title={local.image ? local.name : undefined}
      onRemove={() => change((current) => ({ localFiles: current.localFiles?.filter((_, item) => item !== index) }))}>
      {local.image && <LocalPicture file={local.file} />}
      <span>{local.name}</span>
    </Chip>)}
    {draft.command && <Chip className="command-chip" name={draft.command} onRemove={() => change(() => ({ command: null }))}>
      <span className="chip-marker">/</span>{draft.command.replace(/^\/+/, "")}
    </Chip>}
  </div>;
}
