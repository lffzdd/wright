import { ChatCircleDots, Quotes } from "@phosphor-icons/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { placeOf } from "./findQuote";
import { makeQuote, type Quote, type QuoteSource } from "./quotes";

const GAP = 8;
const EDGE = 8;

type Selected = {
  quote: Quote & { from: QuoteSource }; range: Range; scope: HTMLElement; rect: DOMRect;
};

const SCOPE = "[data-quote-scope]";

const elementOf = (node: Node | null) => (node instanceof Element ? node : node?.parentElement ?? null);

/** The text selected inside one conversation. Text in a box being written, or across both, is none. */
function selectedText(): Selected | null {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null;
  const range = selection.getRangeAt(0).cloneRange();
  const start = elementOf(range.startContainer);
  const scope = start?.closest<HTMLElement>(SCOPE);
  if (!scope || start?.closest("textarea, input, [contenteditable=true]")) return null;
  // Three clicks select a paragraph up to the start of what comes next, which can be outside.
  if (!scope.contains(range.endContainer) && range.endOffset > 0) return null;
  const { quoteScope, quoteSide } = scope.dataset;
  const quote = makeQuote(quoteScope as QuoteSource, selection.toString(), quoteSide ? { side: quoteSide } : {});
  const from = quoteScope as QuoteSource;
  return quote && { quote: { ...quote, from }, range, scope, rect: range.getBoundingClientRect() };
}

/** The same selection after its conversation scrolled; none once it is out of view. */
function scrolledTo(before: Selected | null): Selected | null {
  const now = before && selectedText();
  if (!now) return null;
  const view = now.scope.getBoundingClientRect();
  return now.rect.bottom > view.top && now.rect.top < view.bottom ? now : null;
}

/** Offers to quote the text that was just selected, in this conversation or in the other. */
export function QuotePopover({ onQuote }: { onQuote: (quote: Quote, target: QuoteSource) => void }) {
  const tr = useT();
  const [selected, setSelected] = useState<Selected | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // The browser settles the selection after the event.
    let timer: number | undefined;
    const look = (event: Event) => {
      if (box.current?.contains(event.target as Node)) return;
      if (event instanceof KeyboardEvent && event.key === "Escape") return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setSelected(selectedText()));
    };
    const hide = () => setSelected(null);
    const onEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !box.current) return;
      event.preventDefault();
      event.stopPropagation();
      hide();
    };
    // New output moves the text along while the reader still decides.
    const follow = () => setSelected(scrolledTo);
    const hideWhenGone = () => { if (window.getSelection()?.isCollapsed) hide(); };
    document.addEventListener("pointerup", look);
    document.addEventListener("keyup", look);
    // Before the page's own Escape, which would stop the running turn or close a panel.
    window.addEventListener("keydown", onEscape, true);
    document.addEventListener("selectionchange", hideWhenGone);
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", hide);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("pointerup", look);
      document.removeEventListener("keyup", look);
      window.removeEventListener("keydown", onEscape, true);
      document.removeEventListener("selectionchange", hideWhenGone);
      window.removeEventListener("scroll", follow, true);
      window.removeEventListener("resize", hide);
    };
  }, []);
  useLayoutEffect(() => {
    const node = box.current;
    if (!node || !selected) return;
    const { rect } = selected;
    const left = rect.left + rect.width / 2 - node.offsetWidth / 2;
    const above = rect.top - node.offsetHeight - GAP;
    node.style.left = `${Math.max(EDGE, Math.min(left, window.innerWidth - node.offsetWidth - EDGE))}px`;
    node.style.top = `${above >= EDGE ? above : Math.min(rect.bottom + GAP, window.innerHeight - node.offsetHeight - EDGE)}px`;
  }, [selected]);
  if (!selected) return null;
  const { from } = selected.quote;
  const other = from === "main" ? "side" : "main";
  const pick = (target: QuoteSource) => {
    const { quote, range, scope } = selected;
    const place = placeOf(range, scope, quote.text);
    window.getSelection()?.removeAllRanges();
    setSelected(null);
    onQuote({ ...quote, ...place }, target);
  };
  return createPortal(<div ref={box} className="quote-popover" role="toolbar" aria-label={tr("web.quote.toolbar")}
    onPointerDown={(event) => event.preventDefault()} onMouseDown={(event) => event.preventDefault()}>
    <button type="button" className="text-button" onClick={() => pick(from)}>
      <Quotes size={13} weight="fill" aria-hidden="true" />{tr("web.quote.here")}</button>
    <button type="button" className="text-button" onClick={() => pick(other)}>
      <ChatCircleDots size={14} aria-hidden="true" />{tr(`web.quote.to_${other}`)}</button>
  </div>, document.body);
}
