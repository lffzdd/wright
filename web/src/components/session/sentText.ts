import type { Quote } from "../quote/quotes";

/** The header lines Wright writes per file; see `_CAPTURE_HEADER` in application/workspace/references.py. */
const FILE = String.raw`file (.+?) (?:sha256=[0-9a-f]* (?:captured|captured truncated|binary size=\S+|too_large size=\S+)`
  + String.raw`|missing when the turn started|not read: .*)`;
const ATTACHED = String.raw`attached file (.+?)(?: sha256=[0-9a-f]+ size=\d+ binary| size=\d+(?: at .+)?)?`;
/** What the message names itself, a preset or a conversation, with what the agent is told about it. */
const NAMED = String.raw`(?:preset|conversation) ".*`;
const HEADER = new RegExp(String.raw`^\[(?:${FILE}|${ATTACHED}|${NAMED})\]$`, "gm");

/** What was typed in a sent message, and the files added to it other than by `@[path]`. */
export function splitSentText(text: string): { typed: string; files: string[] } {
  const headers = Array.from(text.matchAll(HEADER));
  if (!headers.length) return { typed: text, files: [] };
  const typed = text.slice(0, headers[0].index).trimEnd();
  const names = new Set(headers.map((match) => match[1] ?? match[2]).filter(Boolean));
  return { typed, files: Array.from(names).filter((name) => !typed.includes(`@[${name}]`)) };
}

/** One text for places without room for the files themselves. */
export function sentText(text: string, quotes: Quote[] = []): string {
  const { typed, files } = splitSentText(text);
  return [typed || quotes.map((quote) => quote.text).join("\n\n"), files.join(", ")].filter(Boolean).join("\n\n");
}
