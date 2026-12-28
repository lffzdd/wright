import { api } from "../api";
import type { Draft } from "../components/composer/draft";
import type { Quote } from "../components/quote/quotes";

/** Uploads the files of a draft that was written before its session ran, and completes what the message carries. */
export async function withLocalFiles(sessionId: string, files: Draft["localFiles"], sent: {
  attachmentIds: string[]; documentIds: string[]; quotes: Quote[];
}) {
  const attachmentIds = [...sent.attachmentIds];
  const documentIds = [...sent.documentIds];
  const pictures = new Map<string, string>();
  for (const file of files ?? []) {
    if (file.image) {
      const record = await api.uploadAttachment(sessionId, file.file) as { id: string };
      attachmentIds.push(record.id);
      pictures.set(file.name, record.id);
    } else documentIds.push((await api.uploadDocument(sessionId, file.file)).id);
  }
  return {
    attachment_ids: attachmentIds, document_ids: documentIds,
    quotes: sent.quotes.map((quote) => ({ ...quote, image: pictures.get(quote.image ?? "") ?? quote.image })),
  };
}
