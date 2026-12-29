import type { ContextItem } from "../../types";

export type Section = {
  key: string; base: string; title: string;
  category?: string; turn?: number; items: ContextItem[]; tokens: number;
};

/** What is sent as one piece: the system message with the skills and memory in it, and the one list of tools. */
const PIECE_OF: Record<string, string> = {
  skills: "system_prompt", memory: "system_prompt", mcp_schemas: "tool_schemas",
};

/** The category whose section holds the items of `category`. */
export const pieceOf = (category: string) => PIECE_OF[category] ?? category;

/** The section a `cat:<id>` or `turn:<index>` key asks for. */
export const sectionKey = (asked: string) => asked.startsWith("cat:") ? `cat:${pieceOf(asked.slice(4))}` : asked;

/**
 * The request in the order it is sent: the system prompt, the tools, then the turns.
 * What is put between the messages of a turn, such as recalled memory, stays in that turn.
 */
export function sectionsOf(
  items: ContextItem[], label: (id: string) => string, turnTitle: (index: number) => string,
  turnLabels: Map<number, string>, again: (title: string, first: ContextItem) => string,
): Section[] {
  const sections: Section[] = [];
  const seen = new Map<string, number>();
  for (const item of items) {
    let last = sections[sections.length - 1];
    const turn = item.turn ?? last?.turn;
    const category = turn != null ? undefined : pieceOf(item.category ?? "");
    const base = turn != null ? `turn:${turn}` : `cat:${category}`;
    if (!last || last.base !== base) {
      // A category that comes back later in the request is a section of its own.
      const part = (seen.get(base) ?? 0) + 1;
      seen.set(base, part);
      const title = turn != null
        ? [turnTitle(turn), turnLabels.get(turn)].filter(Boolean).join(" · ")
        : label(category ?? "");
      last = {
        key: part > 1 ? `${base}#${part}` : base, base, title: part > 1 ? again(title, item) : title,
        category, turn, items: [], tokens: 0,
      };
      sections.push(last);
    }
    last.items.push(item);
    last.tokens += item.tokens;
  }
  return sections;
}

/** Whether a section holds items of more than one kind, so each row says which it is. */
export const isMixed = (section: Section) =>
  section.turn != null || section.items.some((item) => item.category !== section.category);
