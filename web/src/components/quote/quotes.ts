/** Which of the two conversations a quoted text stands in. */
export type QuoteSource = "main" | "side";
/** A message carries its quotes beside its text; the server turns them into text for the model. */
export type Quote = {
  from: QuoteSource; text: string;
  /** The message, reasoning or tool call it was taken from, and which time the text occurs there. */
  at?: string; nth?: number;
  /** The id of the side conversation it stands in, as there can be several. */
  side?: string;
};

/** Longer selections are cut. The server takes a little more, see domain/model/session/quotes.py. */
const QUOTE_LIMIT = 8_000;

export function makeQuote(from: QuoteSource, text: string, place: Pick<Quote, "at" | "nth" | "side"> = {}): Quote | null {
  const trimmed = text.replace(/\n{3,}/g, "\n\n").trim();
  if (!trimmed) return null;
  return { ...place, from, text: trimmed.length > QUOTE_LIMIT ? `${trimmed.slice(0, QUOTE_LIMIT)}…` : trimmed };
}

/** The quotes an event or a saved draft carries. */
export const quotesOf = (value: unknown): Quote[] => (Array.isArray(value) ? value as Quote[] : []);
