import { Quotes } from "@phosphor-icons/react";
import { useContext } from "react";
import { useT } from "../../i18n";
import { RevealQuoteContext } from "./quoteContext";
import type { Quote } from "./quotes";

/** What a message quotes, above its own words. A click goes to where it stands. */
export function SentQuotes({ quotes }: { quotes: Quote[] }) {
  const tr = useT();
  const reveal = useContext(RevealQuoteContext);
  return quotes.map((quote, index) => <button type="button" key={index} className="sent-quote" disabled={!reveal}
    data-tip={tr(`web.quote.show_${quote.from}`)} onClick={() => reveal?.(quote)}>
    <Quotes size={12} weight="fill" aria-hidden="true" /><span>{quote.text}</span>
  </button>);
}
