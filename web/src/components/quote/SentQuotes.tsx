import { CursorClick, Quotes } from "@phosphor-icons/react";
import { useContext } from "react";
import { useT } from "../../i18n";
import { RevealQuoteContext } from "./quoteContext";
import { shownMark, type Quote } from "./quotes";

/** What a message quotes and points at on a page, above its own words. A click goes to where a quote stands. */
export function SentQuotes({ quotes }: { quotes: Quote[] }) {
  const tr = useT();
  const reveal = useContext(RevealQuoteContext);
  return quotes.map((quote, index) => quote.from === "page" ? <div key={index} className="sent-quote sent-mark"
    title={quote.url}>
    <CursorClick size={13} aria-hidden="true" /><span>{shownMark(quote)}</span>
  </div> : <button type="button" key={index} className="sent-quote" disabled={!reveal}
    data-tip={tr(`web.quote.show_${quote.from}`)} onClick={() => reveal?.(quote)}>
    <Quotes size={12} weight="fill" aria-hidden="true" /><span>{quote.text}</span>
  </button>);
}
