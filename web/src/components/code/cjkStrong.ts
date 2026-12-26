import type { TokenizerAndRendererExtension } from "marked";

/** `**` around text without another `**`, where code and escaped characters count as text. */
const STRONG = /^\*\*(?![\s*])((?:\\[^\n]|`[^`]*`|\*(?!\*)|[^\\`*])*?[^\s*\\])\*\*(?!\*)/u;
const EDGE = /^[\p{P}\p{S}]|[\p{P}\p{S}]$/u;
const CJK = /[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]/;

/**
 * Bold text that ends or begins with punctuation and touches a word: `**注意：**先备份`.
 * Markdown tells an opening mark from a closing one by the spaces around it. Chinese and
 * Japanese put none there, so it would leave the asterisks in the text.
 */
export const cjkStrong: TokenizerAndRendererExtension = {
  name: "strong",
  level: "inline",
  start: (source) => source.indexOf("**"),
  tokenizer(source) {
    const match = STRONG.exec(source);
    if (!match || match[1].includes("\n\n") || !EDGE.test(match[1])) return undefined;
    if (!CJK.test(source.slice(0, match[0].length + 1))) return undefined;
    return { type: "strong", raw: match[0], text: match[1], tokens: this.lexer.inlineTokens(match[1]) };
  },
};
