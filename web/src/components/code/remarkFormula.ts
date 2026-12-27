import type { Extension as FromMarkdown } from "mdast-util-from-markdown";
import type { Processor } from "unified";
import { formulaSyntax } from "./formulaSyntax";

/** Which kind of formula a piece of code is, as the class that `markdownElements` draws it by. */
export const FORMULA_CLASSES = ["formula-inline", "formula-display", "formula-unfinished"] as const;

function formulaClass(source: string): (typeof FORMULA_CLASSES)[number] {
  if (/^(?:\$(?!\$)|\\\()/.test(source)) return "formula-inline";
  return source.length > 3 && /(?:\$\$|\\\])\s*$/.test(source) ? "formula-display" : "formula-unfinished";
}

/** A formula is code of its own class, so what cannot draw it still shows how it was written. */
const fromMarkdown = {
  enter: {
    formula(token) {
      const hProperties = { className: [formulaClass(this.sliceSerialize(token))] };
      this.enter({ type: "inlineCode", value: "", data: { hName: "code", hProperties } }, token);
      this.buffer();
    },
    formulaValue(token) { this.config.enter.data.call(this, token); },
  },
  exit: {
    formula(token) {
      const value = this.resume().trim();
      const node = this.stack[this.stack.length - 1];
      if (node.type === "inlineCode") {
        node.value = value;
        // Drawn as it is: the line ends of code would become spaces, and a TeX comment ends with its line.
        node.data = { ...node.data, hChildren: [{ type: "text", value }] };
      }
      this.exit(token);
    },
    formulaValue(token) { this.config.exit.data.call(this, token); },
  },
} satisfies FromMarkdown as FromMarkdown;

/** Reads formulas: `$x$` in a line, `$$x$$` on its own, and with `brackets` also `\(x\)` and `\[x\]`. */
export function remarkFormula(this: Processor, { brackets }: { brackets: boolean }) {
  const data = this.data() as { micromarkExtensions?: unknown[]; fromMarkdownExtensions?: unknown[] };
  (data.micromarkExtensions ??= []).push(formulaSyntax(brackets));
  (data.fromMarkdownExtensions ??= []).push(fromMarkdown);
}
