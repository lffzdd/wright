/** Which of the two conversations a quoted text stands in. */
export type QuoteSource = "main" | "side";
export type Quote = { from: QuoteSource; text: string };

/** Longer selections are cut; the agent has the whole text in its context anyway. */
const QUOTE_LIMIT = 8_000;

/** Written above the quoted lines, so the agent knows where they come from. */
const HEADER: Record<QuoteSource, string> = { main: "[main conversation]", side: "[side conversation]" };
const BLOCK = /^> \[(main|side) conversation\]((?:\n>[^\n]*)+)\n*/gm;

export function makeQuote(from: QuoteSource, text: string): Quote | null {
  const trimmed = text.replace(/\n{3,}/g, "\n\n").trim();
  if (!trimmed) return null;
  return { from, text: trimmed.length > QUOTE_LIMIT ? `${trimmed.slice(0, QUOTE_LIMIT)}…` : trimmed };
}

const quoteBlock = ({ from, text }: Quote) => [HEADER[from], ...text.split("\n")]
  .map((line) => `> ${line}`.trimEnd()).join("\n");

/** The message as it is sent. A command has to come first to be one. */
export function withQuotes(text: string, quotes: Quote[]): string {
  const blocks = quotes.map(quoteBlock).join("\n\n");
  return (text.startsWith("/") ? [text, blocks] : [blocks, text]).filter(Boolean).join("\n\n");
}

/** Takes the quotes out of a sent message. */
export function splitQuotes(sent: string): { quotes: Quote[]; text: string } {
  const quotes: Quote[] = [];
  const text = sent.replace(BLOCK, (_block, from: QuoteSource, lines: string) => {
    quotes.push({ from, text: lines.slice(1).split("\n").map((line) => line.replace(/^> ?/, "")).join("\n") });
    return "\n\n";
  });
  return quotes.length ? { quotes, text: text.trim() } : { quotes, text: sent };
}
