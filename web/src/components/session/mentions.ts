/** What a message names with `@`, and what the agent is told about it. */
export type Mention = {
  kind: "preset" | "conversation" | "file";
  name: string;
  /** The beginning of the id of a conversation. */
  id?: string;
  /** The line after the message that the agent reads. The server writes it when the turn starts (`mentions.py`). */
  told?: string;
};

const NOTE = /^\[(preset|conversation) "(.+?)"(?:[ :].*)\]$/gm;
const TOKEN = /@\[([^\]\n]+)\]/;
/** Only marked: the server takes a bare path for words. An "@" inside a word or an address is none. */
const BARE = /(?<![\w.+/-])@(?:[\w.-]+\/)*[\w.-]+/;
const PATH = new RegExp(`^${BARE.source}$`);
const CONVERSATION = /^(.*?)\s*#([0-9a-f]{6,12})$/;

export const mentionNotes = (text: string): Mention[] => (
  Array.from(text.matchAll(NOTE), ([told, kind, name]) => ({ kind: kind as Mention["kind"], name, told })));

/** What stands in a token. Before the turn starts nothing is told yet, and `presets` says which names are theirs. */
export function namedBy(token: string, notes: Mention[], presets: string[]): Mention {
  const [, title, id] = CONVERSATION.exec(token) ?? [];
  if (id) {
    const plain = title.replaceAll('"', "'");
    const note = notes.find((item) => item.kind === "conversation" && item.name === plain);
    return { kind: "conversation", name: title || id, id, told: note?.told };
  }
  const preset = notes.find((note) => note.kind === "preset" && note.name === token);
  return preset ?? { kind: presets.includes(token) ? "preset" : "file", name: token };
}

type Piece = string | Mention | { path: string };

/** A sent text in pieces: words, what it names, and the bare paths in it. */
export function mentionParts(text: string, notes: Mention[], presets: string[]): Piece[] {
  const called = notes.filter(({ kind }) => kind === "preset").map(({ name }) => name).sort((a, b) => b.length - a.length)
    .map((name) => `(?<![\\w.+/@\`-])@${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w/-]|\\.[A-Za-z0-9])`);
  const pieces = new RegExp(`(${[TOKEN.source.replace("(", "(?:"), ...called, BARE.source].join("|")})`);
  return text.split(pieces).filter(Boolean).map((part) => {
    const token = TOKEN.exec(part)?.[1];
    if (token && part.startsWith("@[")) return namedBy(token.trim(), notes, presets);
    const preset = notes.find((note) => note.kind === "preset" && part === `@${note.name}`);
    if (preset) return preset;
    return PATH.test(part) ? { path: part } : part;
  });
}
