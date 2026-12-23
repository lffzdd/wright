import { ListBullets, X } from "@phosphor-icons/react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type Dispatch,
  type RefObject,
  type SetStateAction,
} from "react";
import { useT } from "../../i18n";

/** Keep these in step with the conversation-stage and outline rules in styles/timeline/ and styles/layout.css. */
export const OUTLINE_DOCK_MIN_ITEMS = 4;
export const TRANSCRIPT_MAX_PX = 820;
export const TRANSCRIPT_MIN_PX = 560;

export type TocItem = {
  id: string;
  text: string;
};

export type TimelineTocRevision = {
  sessionId?: string;
  historyLength: number;
  activeContent?: string;
  activeTurnId?: string;
  timelineLength: number;
};

function tocIdSelector(id: string): string {
  const escaped =
    typeof CSS !== "undefined" && typeof CSS.escape === "function"
      ? CSS.escape(id)
      : id.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  return `[data-toc-id="${escaped}"]`;
}

/** Prompts are direct children of the transcript, so the thousands of nodes inside replies are not searched. */
function headingRows(scroller: HTMLElement): HTMLElement[] {
  const transcript = scroller.querySelector(".timeline") ?? scroller;
  return [...transcript.children].filter((row): row is HTMLElement => (
    row instanceof HTMLElement && row.dataset.tocId !== undefined
  ));
}

function extractTocItems(scroller: HTMLElement): TocItem[] {
  const rows = headingRows(scroller);
  const extracted: TocItem[] = [];
  rows.forEach((row) => {
    const id = row.getAttribute("data-toc-id");
    const text = (row.querySelector(".msg-body")?.textContent || "").replace(/\s+/g, " ").trim();
    if (id && text) extracted.push({ id, text });
  });
  return extracted;
}

function sameItems(a: TocItem[], b: TocItem[]): boolean {
  return (
    a.length === b.length &&
    a.every(
      (item, i) =>
        item.id === b[i].id && item.text === b[i].text
    )
  );
}

function sameTops(a: Record<string, number>, b: Record<string, number>): boolean {
  const ids = Object.keys(b);
  return ids.length === Object.keys(a).length && ids.every((id) => a[id] === b[id]);
}

/** Where each heading's tick sits on the rail, in percent; read in one pass over the headings. */
function readTickTops(scroller: HTMLElement, items: TocItem[], scrollHeight: number): Record<string, number> {
  const rows = new Map<string, HTMLElement>();
  headingRows(scroller).forEach((row) => {
    const id = row.getAttribute("data-toc-id") ?? "";
    if (!rows.has(id)) rows.set(id, row);
  });
  const origin = scroller.scrollTop - scroller.getBoundingClientRect().top;
  const tops: Record<string, number> = {};
  items.forEach((item, index) => {
    const row = rows.get(item.id);
    if (!row) {
      tops[item.id] = 4 + (index / (items.length - 1)) * 92;
      return;
    }
    const anchor = row.getBoundingClientRect().top + origin + Math.min(row.offsetHeight, 56) * 0.35;
    // A tenth of a percent is under a pixel; finer changes would redraw the rail for nothing.
    tops[item.id] = Math.round(Math.min(96, Math.max(4, (anchor / scrollHeight) * 100)) * 10) / 10;
  });
  return tops;
}

export function useTimelineTOC(
  scrollerRef: RefObject<HTMLDivElement | null>,
  revision: TimelineTocRevision
) {
  const [items, setItems] = useState<TocItem[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [tickTops, setTickTops] = useState<Record<string, number>>({});
  const [isOpen, setIsOpen] = useState(false);
  const isManualScrollingRef = useRef(false);
  const scrollLockTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const rafRef = useRef<number | null>(null);
  const lastSessionIdRef = useRef<string | undefined>(revision.sessionId);

  useEffect(() => {
    if (lastSessionIdRef.current !== revision.sessionId) {
      lastSessionIdRef.current = revision.sessionId;
      setIsOpen(false);
      setActiveId(null);
    }
    const scroller = scrollerRef.current;
    if (!scroller) return;
    const extracted = extractTocItems(scroller);
    setItems((prev) => (sameItems(prev, extracted) ? prev : extracted));
  }, [
    scrollerRef,
    revision.sessionId,
    revision.historyLength,
    revision.activeTurnId,
    revision.timelineLength,
  ]);

  const measureTickTops = useCallback(() => {
    const scroller = scrollerRef.current;
    if (!scroller || items.length < 2) {
      setTickTops((previous) => sameTops(previous, {}) ? previous : {});
      return;
    }
    const scrollHeight = scroller.scrollHeight;
    if (scrollHeight <= 0) return;
    const next = readTickTops(scroller, items, scrollHeight);
    setTickTops((previous) => sameTops(previous, next) ? previous : next);
  }, [items, scrollerRef]);

  useLayoutEffect(() => {
    measureTickTops();
    const scroller = scrollerRef.current;
    if (!scroller || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => measureTickTops());
    observer.observe(scroller);
    return () => observer.disconnect();
  }, [measureTickTops, scrollerRef, revision.historyLength, revision.activeContent, revision.timelineLength]);

  useEffect(() => {
    if (items.length < 2 && isOpen) setIsOpen(false);
  }, [items.length, isOpen]);

  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller || items.length < 2) {
      setActiveId(null);
      return;
    }

    const updateActive = () => {
      if (isManualScrollingRef.current) return;
      const headings = headingRows(scroller);
      if (!headings.length) return;

      const scrollerRect = scroller.getBoundingClientRect();
      const nearBottom =
        scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48;
      if (nearBottom) {
        const lastId = headings[headings.length - 1].getAttribute("data-toc-id");
        if (lastId) {
          setActiveId(lastId);
          return;
        }
      }

      let current: string | null = null;
      headings.forEach((heading) => {
        const relativeTop = heading.getBoundingClientRect().top - scrollerRect.top;
        if (relativeTop <= 48) {
          current = heading.getAttribute("data-toc-id");
        }
      });
      setActiveId(current ?? headings[0].getAttribute("data-toc-id"));
    };

    const onScroll = () => {
      if (rafRef.current !== null) return;
      rafRef.current = window.requestAnimationFrame(() => {
        rafRef.current = null;
        updateActive();
        measureTickTops();
      });
    };

    scroller.addEventListener("scroll", onScroll, { passive: true });
    updateActive();
    measureTickTops();

    return () => {
      scroller.removeEventListener("scroll", onScroll);
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [items, measureTickTops, scrollerRef]);

  const scrollToHeading = useCallback(
    (id: string) => {
      const scroller = scrollerRef.current;
      if (!scroller) return;
      const target = scroller.querySelector<HTMLElement>(tocIdSelector(id));
      if (!target) return;

      setActiveId(id);
      scroller.dispatchEvent(new Event("tocjump"));
      isManualScrollingRef.current = true;
      if (scrollLockTimerRef.current) clearTimeout(scrollLockTimerRef.current);
      scrollLockTimerRef.current = setTimeout(() => {
        isManualScrollingRef.current = false;
      }, 800);

      const scrollerRect = scroller.getBoundingClientRect();
      const targetRect = target.getBoundingClientRect();
      const targetTop = targetRect.top - scrollerRect.top + scroller.scrollTop - 44;
      const clampedTop = Math.max(0, targetTop);

      if (typeof scroller.scrollTo === "function") {
        scroller.scrollTo({ top: clampedTop, behavior: "smooth" });
      } else {
        scroller.scrollTop = clampedTop;
      }
    },
    [scrollerRef]
  );

  useEffect(() => {
    return () => {
      if (scrollLockTimerRef.current) clearTimeout(scrollLockTimerRef.current);
    };
  }, []);

  return {
    items,
    activeId,
    tickTops,
    isOpen,
    setIsOpen,
    scrollToHeading,
  };
}

export type TimelineTOCProps = {
  items: TocItem[];
  activeId: string | null;
  isOpen: boolean;
  setIsOpen: Dispatch<SetStateAction<boolean>>;
  scrollToHeading: (id: string) => void;
};

export function TimelineTOC({
  items,
  activeId,
  isOpen,
  setIsOpen,
  scrollToHeading,
}: TimelineTOCProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const tr = useT();

  useEffect(() => {
    if (!isOpen || !activeId || !listRef.current) return;
    const activeEl = listRef.current.querySelector<HTMLElement>(".timeline-toc-item.active");
    const nav = activeEl?.closest(".timeline-toc-nav");
    if (!activeEl || !(nav instanceof HTMLElement)) return;
    const navRect = nav.getBoundingClientRect();
    const itemRect = activeEl.getBoundingClientRect();
    if (itemRect.top < navRect.top) nav.scrollTop -= navRect.top - itemRect.top;
    else if (itemRect.bottom > navRect.bottom) nav.scrollTop += itemRect.bottom - navRect.bottom;
  }, [isOpen, activeId]);

  useEffect(() => {
    if (!isOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [isOpen, setIsOpen]);

  if (items.length < 2) return null;

  return (
    <div className="timeline-toc-anchor" ref={containerRef}>
      <button
        type="button"
        className={`timeline-toc-trigger ${isOpen ? "open" : ""}`}
        aria-expanded={isOpen}
        aria-label={tr("web.toc")}
        title={tr("web.toc")}
        onClick={() => setIsOpen((prev) => !prev)}
      >
        <ListBullets size={13} weight="bold" />
        <span className="timeline-toc-trigger-label">{tr("web.toc")}</span>
        <span className="timeline-toc-trigger-count">{items.length}</span>
      </button>

      {isOpen && (
        <div className="timeline-toc-panel" role="dialog" aria-label={tr("web.toc")}>
          <div className="timeline-toc-header">
            <span className="timeline-toc-title">{tr("web.toc")}</span>
            <span className="timeline-toc-count-pill">{items.length}</span>
            <button
              type="button"
              className="timeline-toc-close"
              aria-label={tr("web.toc_close")}
              onClick={() => setIsOpen(false)}
            >
              <X size={12} weight="bold" />
            </button>
          </div>
          <nav className="timeline-toc-nav" aria-label={tr("web.toc")}>
            <ul className="timeline-toc-list" ref={listRef}>
              {items.map((item) => {
                const isActive = activeId === item.id;
                return (
                  <li key={item.id} className="timeline-toc-list-item">
                    <button
                      type="button"
                      className={`timeline-toc-item ${isActive ? "active" : ""}`}
                      aria-current={isActive ? "true" : undefined}
                      title={item.text}
                      onClick={() => {
                        scrollToHeading(item.id);
                        setIsOpen(false);
                      }}
                    >
                      <span className="timeline-toc-item-text">{item.text}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>
        </div>
      )}
    </div>
  );
}
