import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { emptyDraft, withQuote, type Draft } from "../components/composer/draft";
import type { QuoteTarget } from "../components/quote/quoteContext";
import type { Quote, QuoteSource } from "../components/quote/quotes";
import type { SideSummary } from "../types";
import type { useDrafts } from "./useDrafts";

/** How often the list is read again while one of them answers. */
const BUSY_MS = 3_000;
/** A title is written shortly after the first answer. */
const TITLE_MS = 5_000;
const NONE: SideSummary[] = [];

/** An id for a new one; see domain/model/session/side.py. */
export const newSideId = (sessionId: string) => `${sessionId}-side-${crypto.randomUUID().slice(0, 8)}`;

/**
 * The side conversations of the open session: which there are, and what moves between them and the main one.
 * Each is a session of its own, which its tab connects to; see useSideChat.
 */
export function useSideChats({
  mainId, live, drafts, toMain, showSide, showMain, onFilesChanged, onMissing, onError,
}: {
  mainId: string | null;
  live: boolean;
  drafts: Pick<ReturnType<typeof useDrafts>, "draftFor" | "draftsRef" | "updateDraft">;
  /** Changes the draft of the main conversation and shows it. */
  toMain: (patch: (current: Draft) => Draft) => void;
  showSide: (sideId: string) => void;
  showMain: () => void;
  onFilesChanged: () => void;
  /** The quoted text is no longer on the page. */
  onMissing: () => void;
  onError: (reason: unknown) => void;
}) {
  const { updateDraft } = drafts;
  const [listed, setListed] = useState<{ main: string; sides: SideSummary[] } | null>(null);
  const [quoteTarget, setQuoteTarget] = useState<QuoteTarget | null>(null);
  /** The one looked at last, kept up to date by the panel; a quote goes there. */
  const current = useRef<string | null>(null);
  const shown = useRef(mainId);
  const latest = useRef(0);
  useEffect(() => { shown.current = mainId; }, [mainId]);
  const load = useCallback(async () => {
    const main = shown.current;
    if (!main) return;
    const request = ++latest.current;
    const { sides } = await api.sides(main).catch(() => ({ sides: null }));
    // One that could not be read leaves what is known. So does an answer that a later question overtook:
    // it may still have a side chat that was deleted since.
    if (sides && shown.current === main && request === latest.current) setListed({ main, sides });
  }, []);
  useEffect(() => { void load(); }, [mainId, load]);
  const sides = listed?.main === mainId ? listed.sides : NONE;
  const busy = sides.some((side) => side.execution !== "idle");
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => { void load(); }, BUSY_MS);
    // Reads the title too, once the last one is done.
    return () => { window.clearInterval(timer); window.setTimeout(() => { void load(); }, TITLE_MS); };
  }, [busy, load]);

  const quote = (item: Quote, target: QuoteSource) => {
    if (!mainId) return;
    const add = (draft: Draft) => withQuote(draft, item);
    if (target === "main") { toMain(add); return; }
    const sideId = item.side ?? current.current ?? newSideId(mainId);
    updateDraft(sideId, add);
    showSide(sideId);
  };
  const reveal = (item: Quote) => {
    if (item.from === "side") {
      // One without an id is from the time when a session had only one, with this name.
      const sideId = item.side ?? (mainId && `${mainId}-side`);
      if (!sideId || !(sideId === current.current || sides.some((side) => side.session_id === sideId))) {
        onMissing();
        return;
      }
      showSide(sideId);
    } else showMain();
    setQuoteTarget({ quote: item, request: Date.now(), onMissing });
  };
  return {
    mainId, live, drafts, sides, current, load, quote, reveal, quoteTarget, toMain, onFilesChanged,
    /** Its tab was closed. */
    leave: (sideId: string) => {
      if (mainId) api.leaveSide(mainId, sideId).then(load, onError);
    },
    rename: (sideId: string, title: string) => {
      if (title.trim()) api.relabel(sideId, title.trim()).then(load, onError);
    },
    remove: (sideId: string) => {
      if (!mainId) return;
      api.deleteSide(mainId, sideId).then(() => {
        updateDraft(sideId, () => emptyDraft());
        return load();
      }).catch(onError);
    },
  };
}

export type SideChats = ReturnType<typeof useSideChats>;
