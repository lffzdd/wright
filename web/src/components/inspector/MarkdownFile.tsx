import { useMemo } from "react";
import { MarkdownContent } from "../code/Markdown";

export const isMarkdown = (path: string) => /\.(md|markdown)$/i.test(path);

/** The front matter of a file as the settings it is; Markdown alone would make a heading of it. */
export function documentText(text: string): string {
  const [, front, body] = text.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/) ?? [null, "", text];
  return front ? `\`\`\`yaml\n${front}\n\`\`\`\n\n${body}` : body;
}

/** A Markdown file as the document it is written to be. */
export function MarkdownFile({ text, label }: { text: string; label: string }) {
  const content = useMemo(() => documentText(text), [text]);
  return <div className="file-document" role="region" aria-label={label} tabIndex={0}>
    <MarkdownContent content={content} breaks={false} /></div>;
}
