import { useContext, useEffect, useState } from "react";
import { useT } from "../../i18n";
import { RevealCallContext } from "../timeline/revealCall";

// The terminal interface folds the same way, in interfaces/tui/blocks.py.
const OPEN_LINES = 15;
const OPEN_LENGTH = 2000;
const EDGE_LINES = 5;
const EDGE_LENGTH = 500;

/** An "@" inside a word or an address, as in name@example.com, refers to no file. */
function withReferences(text: string) {
  return text.split(/((?<![\w.+/-])@(?:[\w.-]+\/)*[\w.-]+)/g).map((part, index) => part.startsWith("@")
    ? <span className="prompt-reference" key={`${part}-${index}`}>{part}</span> : part);
}

/**
 * What the person wrote. A long text, such as a pasted log, shows its beginning
 * and end: the question is in one of them.
 */
export function SentText({ text, id }: { text: string; id?: string }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const reveal = useContext(RevealCallContext);
  const quoted = reveal?.quote && id && reveal.tocId === id ? reveal.request : 0;
  useEffect(() => { if (quoted) setOpen(true); }, [quoted]);
  const lines = text.split("\n");
  if (lines.length <= OPEN_LINES && text.length <= OPEN_LENGTH) {
    return <p className="msg-body">{withReferences(text)}</p>;
  }
  const toggle = <button type="button" className="msg-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
    {tr(open ? "web.message_less" : "web.message_more")}
  </button>;
  if (open) return <div className="msg-body">{withReferences(text)}{toggle}</div>;
  return <div className="msg-body">
    {withReferences(lines.slice(0, EDGE_LINES).join("\n").slice(0, EDGE_LENGTH))}
    {toggle}
    {withReferences(lines.slice(-EDGE_LINES).join("\n").slice(-EDGE_LENGTH))}
  </div>;
}
