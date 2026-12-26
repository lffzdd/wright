import { useMemo } from "react";
import { MarkdownContent } from "../code/Markdown";
import { FileContext, useFileContext, type FileResolverMeta } from "../code/openFile";

export const isMarkdown = (path: string) => /\.(md|markdown)$/i.test(path);

/** The front matter of a file as the settings it is; Markdown alone would make a heading of it. */
export function documentText(text: string): string {
  const [, front, body] = text.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/) ?? [null, "", text];
  return front ? `\`\`\`yaml\n${front}\n\`\`\`\n\n${body}` : body;
}

/** An address in a document, from the top of the project. Null when it leads out of it. */
export function fromDocument(document: string, address: string): string | null {
  const parts = document.split("/").slice(0, -1);
  for (const part of address.split("/")) {
    if (part === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else if (part && part !== ".") parts.push(part);
  }
  return `./${parts.join("/")}`;
}

/** Finds what a document names: beside the document first, then as in a conversation. */
function useDocumentFiles(document: string): FileResolverMeta {
  const files = useFileContext();
  return useMemo(() => {
    const beside = (raw: string) => (raw.startsWith("/") ? null : fromDocument(document, raw));
    return {
      ...files,
      resolve: (raw) => {
        const address = beside(raw);
        return (address && files.resolve(address)) ?? files.resolve(raw);
      },
      requestResolve: (raw) => {
        const address = beside(raw);
        if (address) files.requestResolve?.(address);
        files.requestResolve?.(raw);
      },
    };
  }, [document, files]);
}

/** A Markdown file as the document it is written to be. */
export function MarkdownFile({ text, label }: { text: string; label: string }) {
  const content = useMemo(() => documentText(text), [text]);
  const files = useDocumentFiles(label);
  return <div className="file-document" role="region" aria-label={label} tabIndex={0}>
    <FileContext.Provider value={files}><MarkdownContent content={content} breaks={false} /></FileContext.Provider>
  </div>;
}
