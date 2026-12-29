import { formatTokens } from "../../numbers";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { isImeComposing, trapTabKey } from "../ui/keyboard";
import { ArrowsInLineVertical, ArrowsOutLineVertical, CaretRight, MagnifyingGlass, Warning, X } from "@phosphor-icons/react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import type { ContextItem, ContextRequest } from "../../types";
import { Icon } from "../ui/Icon";
import { markRevealed } from "../ui/revealMark";
import { ContentBody } from "./ItemContent";
import { type ConversationJump, exact, itemName, ItemRow, Shade } from "./ContextDetail";

type Section = {
  key: string; base: string; title: string;
  category?: string; turn?: number; items: ContextItem[]; tokens: number
};

/** Consecutive items of one category, or of one turn, form a section, in request order. */
type CopyState = "" | "ok" | "failed";
const COPY_LABELS: Record<CopyState, string> = {
  "": "web.context.copy_json", ok: "web.context.copied", failed: "web.context.copy_failed",
};
function CopyGlyph({ state }: { state: CopyState }) {
  if (state === "ok") return <Icon name="check" size={14} />;
  if (state === "failed") return <Warning size={14} aria-hidden="true" />;
  return <Icon name="copy" size={14} />;
}

function sectionsOf(
  items: ContextItem[], label: (id: string) => string, turnTitle: (index: number) => string,
  turnLabels: Map<number, string>, again: (title: string, first: ContextItem) => string,
): Section[] {
  const sections: Section[] = [];
  const seen = new Map<string, number>();
  for (const item of items) {
    const base = item.turn != null ? `turn:${item.turn}` : `cat:${item.category ?? ""}`;
    let last = sections[sections.length - 1];
    if (!last || last.base !== base) {
      // A category that comes back later in the request is a section of its own.
      const part = (seen.get(base) ?? 0) + 1;
      seen.set(base, part);
      const title = item.turn != null
        ? [turnTitle(item.turn), turnLabels.get(item.turn)].filter(Boolean).join(" · ")
        : label(item.category ?? "");
      const category = item.turn != null ? undefined : item.category;
      last = { key: part > 1 ? `${base}#${part}` : base, base, title: part > 1 ? again(title, item) : title, category, turn: item.turn, items: [], tokens: 0 };
      sections.push(last);
    }
    last.items.push(item);
    last.tokens += item.tokens;
  }
  return sections;
}

/** What was folded and opened, and where it was scrolled, per session; kept until reload. */
type Remembered = { expanded: Set<string>; open: Set<string>; scroll: number };
const remembered = new Map<string, Remembered>();

const matches = (item: ContextItem, needle: string) =>
  [item.label, item.detail, item.content].some((value) => value?.toLowerCase().includes(needle));

/** Where the shown request and its total come from. */
function sourceOf(data: ContextRequest): string {
  if (data.saved) return `web.context.request_saved.${data.saved}`;
  return data.calibrated_used != null ? "web.context.request_calibrated" : "web.context.request_estimated";
}

/** The key of the request parameters among the unfolded sections. */
const PARAMS = "params";

function RequestParams({ params, open, onToggle }: {
  params: Record<string, unknown>; open: boolean; onToggle: () => void;
}) {
  const tr = useT();
  if (!Object.keys(params).length) return null;
  return <section className={`ctx-request-section${open ? " open" : ""}`}>
    <button type="button" className="ctx-group-head" aria-expanded={open} onClick={onToggle}>
      <CaretRight size={11} className="ctx-caret" aria-hidden="true" />
      <span className="ctx-dot ctx-c-params" aria-hidden="true" />
      <span className="ctx-request-section-title">{tr("web.context.params")}</span>
      <span className="ctx-legend-tokens">{typeof params.model === "string" ? params.model : ""}</span>
    </button>
    {open ? <div className="ctx-content"><ContentBody text={JSON.stringify(params, null, 2)} /></div> : null}
  </section>;
}

/** Every item of the next request, in the order it is sent, with a table of contents. */
export function ContextRequestDialog({
  load, sessionId, memoryKey, focus, section: focusSection, label, onClose, conversation,
  title, extra, after, failedText, sourceText,
}: {
  load: (raw?: boolean) => Promise<ContextRequest>;
  /** Whose pictures it shows. */
  sessionId?: string;
  /** Heading in place of "Full request". */
  title?: string;
  /** Shown in the header after the token count. */
  extra?: ReactNode;
  /** Shown below the request's sections, once loaded. */
  after?: ReactNode;
  /** Said when loading fails, in place of the default. */
  failedText?: string;
  /** Where the token total comes from, in place of the default. */
  sourceText?: string;
  /** Folding and scroll are restored for the same key when the dialog opens again. */
  memoryKey?: string;
  /** Item to scroll to and open once loaded. */
  focus?: string;
  /** Section to scroll to once loaded, as `cat:<id>` or `turn:<index>`. */
  section?: string;
  label: (id: string) => string;
  onClose: () => void;
  /** Jumps to the conversation; the dialog closes first. */
  conversation?: ConversationJump;
}) {
  const tr = useT();
  const [data, setData] = useState<ContextRequest | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState("");
  // Sections start folded, so the request reads as an outline. Reopening keeps
  // what was unfolded last time; a jump adds its target to that.
  const saved = useRef(memoryKey ? remembered.get(memoryKey) : undefined);
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const next = new Set(saved.current?.expanded);
    if (focusSection) next.add(focusSection);
    return next;
  });
  const [open, setOpen] = useState<Set<string>>(() => {
    const next = new Set(saved.current?.open);
    if (focus) next.add(focus);
    return next;
  });
  const latest = useRef({ expanded, open });
  latest.current = { expanded, open };
  const { status: copyStatus, copy: copyPayload } = useCopyFeedback(2000);
  const copyMap: Record<typeof copyStatus, CopyState> = { idle: "", copied: "ok", failed: "failed" };
  const copied = copyMap[copyStatus];
  const dialog = useRef<HTMLDivElement>(null);
  const main = useRef<HTMLDivElement>(null);
  const restore = useRef<Element | null>(document.activeElement);
  const focused = useRef(false);

  useEffect(() => {
    dialog.current?.focus();
    const previous = restore.current;
    const body = main.current;
    return () => {
      if (memoryKey) remembered.set(memoryKey, { ...latest.current, scroll: body?.scrollTop ?? 0 });
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, [memoryKey]);

  useEffect(() => {
    let current = true;
    setData(null); setFailed(false);
    load().then((result) => { if (current) setData(result); }).catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [load]);

  // Back where it was left, unless the dialog was opened to show something.
  useEffect(() => {
    if (!data || focus || focusSection || focused.current) return;
    focused.current = true;
    if (main.current && saved.current?.scroll) main.current.scrollTop = saved.current.scroll;
  }, [data, focus, focusSection]);

  const turnLabels = useMemo(() => new Map((data?.turns ?? []).map((turn) => [turn.index, turn.label])), [data]);
  const sections = useMemo(() => sectionsOf(data?.items ?? [], label, (index) => tr("web.context.turn", { n: index + 1 }), turnLabels,
    (name, first) => `${name} · ${itemName(first, tr)}`), [data, label, tr, turnLabels]);
  const needle = filter.trim().toLowerCase();
  const shown = useMemo(() => needle
    ? sections
      .map((section) => ({ ...section, items: section.items.filter((item) => matches(item, needle)) }))
      .filter((section) => section.items.length > 0)
    : sections, [sections, needle]);
  const matchCount = shown.reduce((sum, section) => sum + section.items.length, 0);
  const heaviest = Math.max(...sections.map((section) => section.tokens), 1);

  useEffect(() => {
    if (!data || !focusSection || focus || focused.current) return;
    const head = main.current?.querySelector<HTMLElement>(`[data-section="${focusSection}"]`);
    if (!head) return;
    focused.current = true;
    head.scrollIntoView?.({ block: "start" });
    markRevealed(head.querySelector<HTMLElement>(":scope > .ctx-group-head") ?? head);
  }, [data, focus, focusSection]);

  useEffect(() => {
    if (!data || !focus || focused.current) return;
    // Unfold the section holding the focused item first; the row renders after.
    const home = sections.find((section) => section.items.some((item) => item.id === focus));
    if (home && !expanded.has(home.key)) {
      setExpanded((previous) => new Set(previous).add(home.key));
      return;
    }
    const row = [...(main.current?.querySelectorAll<HTMLElement>("[data-anchor]") ?? [])].find((element) => element.dataset.anchor === focus);
    if (!row) return;
    focused.current = true;
    row.scrollIntoView?.({ block: "center" });
    markRevealed(row);
  }, [data, focus, sections, expanded]);

  const jump = (key: string) => {
    setExpanded((previous) => new Set(previous).add(key));
    requestAnimationFrame(() => {
      const section = main.current?.querySelector<HTMLElement>(`[data-section="${key}"]`);
      if (!section) return;
      section.scrollIntoView?.({ block: "start" });
      markRevealed(section.querySelector<HTMLElement>(":scope > .ctx-group-head") ?? section);
    });
  };
  const toggleSection = (key: string) => setExpanded((previous) => {
    const next = new Set(previous);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const allOpen = sections.length > 0 && sections.every((section) => expanded.has(section.key));
  const toggleItem = (id: string) => setOpen((previous) => {
    const next = new Set(previous);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const copy = () => copyPayload(async () => {
    const raw = await load(true);
    return JSON.stringify(raw.request ?? {}, null, 2);
  });
  const jumpOf = (item: ContextItem) => {
    const go = conversation?.(item);
    return go ? () => { onClose(); go(); } : undefined;
  };
  // The same total as the ring: anchored on the provider's last count when there is one.
  const headline = data ? data.calibrated_used ?? data.used ?? data.tokens : 0;
  const itemId = (item: ContextItem, index: number) => item.id ?? `${item.label}-${index}`;

  return createPortal(<div className="ctx-request-backdrop" onPointerDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="ctx-request" role="dialog" aria-modal="true" aria-labelledby="ctx-request-title" ref={dialog} tabIndex={-1}
      onKeyDown={(event) => {
        if (isImeComposing(event)) return;
        trapTabKey(dialog.current, event);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(); }
      }}>
      <header className="ctx-request-bar">
        <h2 id="ctx-request-title">{title ?? tr("web.context.full_request")}</h2>
        {data ? <span className="ctx-legend-tokens" title={`${exact.format(headline)} tok`}>{formatTokens(headline)}{data.limit ? ` / ${formatTokens(data.limit)}` : ""}</span> : null}
        {data ? <span className="ctx-request-source">
          {sourceText ?? tr(sourceOf(data))}
        </span> : null}
        {extra}
        <label className="ctx-filter ctx-request-search">
          <MagnifyingGlass size={12} aria-hidden="true" />
          <input type="search" value={filter} placeholder={tr("web.context.search")} aria-label={tr("web.context.search")} onChange={(event) => setFilter(event.target.value)} />
        </label>
        {needle ? <span className="ctx-request-count" role="status">{tr("web.context.matches", { count: matchCount })}</span> : null}
        <button type="button" className="icon-button ctx-request-tool" disabled={!data}
          title={tr(allOpen ? "web.context.collapse_all" : "web.context.expand_all")} aria-label={tr(allOpen ? "web.context.collapse_all" : "web.context.expand_all")}
          onClick={() => setExpanded(new Set(allOpen ? [] : [PARAMS, ...sections.map((section) => section.key)]))}>
          {allOpen ? <ArrowsInLineVertical size={14} aria-hidden="true" /> : <ArrowsOutLineVertical size={14} aria-hidden="true" />}
        </button>
        <button type="button" className={`icon-button ctx-request-tool${copied ? ` ${copied}` : ""}`} disabled={!data}
          onClick={() => void copy()}
          title={tr(COPY_LABELS[copied])} aria-label={tr(COPY_LABELS[copied])}>
          <CopyGlyph state={copied} />
        </button>
        <button type="button" className="icon-button" aria-label={tr("web.context.close")} title={tr("web.context.close")} onClick={onClose}><X size={14} aria-hidden="true" /></button>
      </header>
      <div className="ctx-request-body">
        <nav className="ctx-request-toc" aria-label={tr("web.context.contents")}>
          <ol>
            {shown.map((section) => <li key={section.key}>
              <button type="button" onClick={() => jump(section.key)} title={`${exact.format(section.tokens)} tok`}>
                <span className={`ctx-dot ctx-c-${section.category ?? "turn"}`} aria-hidden="true" />
                <span className="ctx-request-toc-label">{section.title}</span>
                <span className="ctx-legend-tokens">{formatTokens(section.tokens)}</span>
                <Shade value={section.tokens} max={heaviest} />
              </button>
            </li>)}
          </ol>
        </nav>
        <div className="ctx-request-main" ref={main}>
          {!data && !failed ? <p className="hint" role="status">{tr("web.context.loading")}</p> : null}
          {failed ? <p className="hint">{failedText ?? tr("web.context.detail_unavailable")}</p> : null}
          {data && shown.length === 0 ? <p className="empty-small">{tr("web.context.no_match")}</p> : null}
          {data?.params && !needle ? <RequestParams params={data.params} open={expanded.has(PARAMS)}
            onToggle={() => toggleSection(PARAMS)} /> : null}
          {shown.map((section) => {
            // While searching, every section with a match is open.
            const isOpen = Boolean(needle) || expanded.has(section.key);
            return <section key={section.key} className={`ctx-request-section${isOpen ? " open" : ""}`} data-section={section.key}>
              <button type="button" className="ctx-group-head" aria-expanded={isOpen} onClick={() => toggleSection(section.key)}>
                <CaretRight size={11} className="ctx-caret" aria-hidden="true" />
                <span className={`ctx-dot ctx-c-${section.category ?? "turn"}`} aria-hidden="true" />
                <span className="ctx-request-section-title">{section.title}</span>
                <span className="ctx-count">{section.items.length}</span>
                <span className="ctx-legend-tokens">{formatTokens(section.tokens)}</span>
              </button>
              {isOpen ? <ul className="ctx-detail-list">
                {section.items.map((item, index) => {
                  const id = itemId(item, index);
                  return <ItemRow key={id} item={item} sessionId={sessionId} anchor={id}
                    open={open.has(id)} onToggle={() => toggleItem(id)} onConversation={jumpOf(item)}
                    highlight={needle || undefined}
                    categoryLabel={section.turn != null && item.category ? label(item.category) : undefined} />;
                })}
              </ul> : null}
            </section>;
          })}
          {data ? after : null}
        </div>
      </div>
    </div>
  </div>, document.body);
}
