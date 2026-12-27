import type { RootContent } from "mdast";
import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import { unified } from "unified";
import { remarkFormula } from "./remarkFormula";

/** A top-level part of a text that is drawn by itself, so a growing answer only redraws its end. */
export type MarkdownBlock = { text: string; code?: undefined } | { code: string; lang?: string; closed: boolean };

type Part = { start: number; end: number; node: RootContent };
type Split = { content: string; chat: boolean; parts: Part[] };

export const GFM_OPTIONS = { singleTilde: false };
const parser = (chat: boolean) => unified().use(remarkParse).use(remarkGfm, GFM_OPTIONS)
  .use(remarkFormula, { brackets: chat }).freeze();
const chatParser = parser(true);
const documentParser = parser(false);

/** Texts that may still grow: a few answers can be written at the same time. */
const RECENT_LIMIT = 8;
const recent: Split[] = [];

function parseParts(content: string, from: number, chat: boolean): Part[] {
  return (chat ? chatParser : documentParser).parse(content.slice(from)).children.map((node) => {
    const offset = from + (node.position?.start.offset ?? 0);
    return {
      // The indent of the first line belongs to the block.
      start: Math.max(from, content.lastIndexOf("\n", offset - 1) + 1),
      end: from + (node.position?.end.offset ?? 0),
      node,
    };
  });
}

/**
 * What is added to a text can still change its last block, or join it to the one before: the start of
 * `**bold**` reads as a line across the page after its second asterisk. Everything above stays as it is.
 */
function splitParts(content: string, chat: boolean): Part[] {
  const index = recent.findIndex((split) => split.chat === chat && content.startsWith(split.content));
  const [earlier] = index < 0 ? [] : recent.splice(index, 1);
  let parts = earlier?.parts ?? [];
  if (!earlier || earlier.content.length !== content.length) {
    const kept = parts.slice(0, -2);
    parts = [...kept, ...parseParts(content, parts[kept.length]?.start ?? 0, chat)];
  }
  recent.unshift({ content, chat, parts });
  recent.length = Math.min(recent.length, RECENT_LIMIT);
  return parts;
}

/** An element written as HTML can hold Markdown between its tags, so what lies between stays in one block. */
function joinHtml(parts: Part[]): Part[] {
  const isHtml = (part: Part) => part.node.type === "html";
  const first = parts.findIndex(isHtml);
  const last = parts.length - 1 - [...parts].reverse().findIndex(isHtml);
  if (first < 0 || first === last) return parts;
  const joined: Part = { start: parts[first].start, end: parts[last].end, node: parts[first].node };
  return [...parts.slice(0, first), joined, ...parts.slice(last + 1)];
}

/** Whether the fence around a block of code has come to its end. One without a fence has none to wait for. */
const isClosed = (source: string) => !/^\s*(?:```|~~~)/.test(source) || /\n\s*(?:`{3,}|~{3,})\s*$/.test(source);

/** `chat` reads the formulas of a message, as `remarkFormula` says. */
export function markdownBlocks(content: string, chat = true): MarkdownBlock[] {
  const parts = splitParts(content, chat);
  // Footnotes are numbered and listed across the whole text.
  if (parts.some((part) => part.node.type === "footnoteDefinition")) return [{ text: content }];
  const isDefinition = (part: Part) => part.node.type === "definition";
  const definitions = parts.filter(isDefinition).map((part) => content.slice(part.start, part.end)).join("\n");
  return joinHtml(parts.filter((part) => !isDefinition(part))).map(({ start, end, node }) => {
    const text = content.slice(start, end);
    if (node.type === "code") return { code: node.value, lang: node.lang ?? undefined, closed: isClosed(text) };
    return { text: definitions && text.includes("[") ? `${text}\n\n${definitions}` : text };
  });
}
