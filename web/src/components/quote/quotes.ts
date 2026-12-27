/** Which of the two conversations a quoted text stands in. */
export type QuoteSource = "main" | "side";
export type Quote = {
  from: QuoteSource; text: string;
  /** The message, reasoning or tool call it was taken from, and which time the text occurs there. */
  at?: string; nth?: number;
};

/** Longer selections are cut; the agent has the whole text in its context anyway. */
const QUOTE_LIMIT = 8_000;

/** Written above the quoted lines, so the agent knows where they come from. */
function header({ from, at, nth }: Quote): string {
  const place = at ? `, ${at}${nth && nth > 1 ? ` ${nth}` : ""}` : "";
  return `[${from} conversation${place}]`;
}
const BLOCK = /^> \[(main|side) conversation(?:, ([^\s\]]+)(?: (\d+))?)?\]((?:\n>[^\n]*)+)\n*/gm;

export function makeQuote(from: QuoteSource, text: string, place: Pick<Quote, "at" | "nth"> = {}): Quote | null {
  const trimmed = text.replace(/\n{3,}/g, "\n\n").trim();
  if (!trimmed) return null;
  return { ...place, from, text: trimmed.length > QUOTE_LIMIT ? `${trimmed.slice(0, QUOTE_LIMIT)}…` : trimmed };
}

const quoteBlock = (quote: Quote) => [header(quote), ...quote.text.split("\n")]
  .map((line) => `> ${line}`.trimEnd()).join("\n");

/** The message as it is sent. A command has to come first to be one. */
export function withQuotes(text: string, quotes: Quote[]): string {
  const blocks = quotes.map(quoteBlock).join("\n\n");
  return (text.startsWith("/") ? [text, blocks] : [blocks, text]).filter(Boolean).join("\n\n");
}

/** Takes the quotes out of a sent message. */
export function splitQuotes(sent: string): { quotes: Quote[]; text: string } {
  const quotes: Quote[] = [];
  const read = (_block: string, from: QuoteSource, at?: string, nth?: string, lines = "") => {
    const place = at ? { at, nth: Number(nth ?? 1) } : {};
    quotes.push({ ...place, from, text: lines.slice(1).split("\n").map((line) => line.replace(/^> ?/, "")).join("\n") });
    return "\n\n";
  };
  const text = sent.replace(BLOCK, read);
  return quotes.length ? { quotes, text: text.trim() } : { quotes, text: sent };
}
