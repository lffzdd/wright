import { useMemo } from "react";
import { api } from "../api";
import { withQuote } from "../components/composer/draft";
import type { PageMarks } from "../components/inspector/page/pageMarks";
import type { Attachment } from "../types";
import type { useDrafts } from "./useDrafts";
import { sendComposer } from "./useWorkspaceLayout";

/** Puts what the user points at on a page into the message of the main conversation. */
export function usePageMarks(
  mainId: string | null, live: boolean, { draftFor, updateDraft }: Pick<ReturnType<typeof useDrafts>, "draftFor" | "updateDraft">,
): PageMarks | null {
  const quotes = mainId ? draftFor(mainId).quotes : undefined;
  return useMemo(() => mainId ? {
    marks: (quotes ?? []).filter((quote) => quote.from === "page"),
    add: async (mark, picture, send) => {
      const file = picture && new File([picture], `page-${mark.mark}.png`, { type: "image/png" });
      // A picture that cannot be kept does not hold the words back.
      const uploaded = file && live
        ? await api.uploadAttachment(mainId, file).then((record) => record as Attachment, () => null) : null;
      updateDraft(mainId, (draft) => ({
        ...withQuote(draft, { ...mark, ...(file ? { image: uploaded?.id ?? file.name } : {}) }),
        ...(uploaded ? { attachments: [...draft.attachments, uploaded] } : {}),
        ...(file && !live ? { localFiles: [...(draft.localFiles ?? []), { name: file.name, file, image: true }] } : {}),
      }));
      if (send) sendComposer();
    },
  } : null, [mainId, live, quotes, updateDraft]);
}
