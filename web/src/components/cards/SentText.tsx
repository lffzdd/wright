import { useContext, useEffect, useState } from "react";
import { useT } from "../../i18n";
import { WorksContext } from "../../app/useWorks";
import { mentionParts, type Mention } from "../session/mentions";
import { RevealCallContext } from "../timeline/revealCall";
import { MentionChip } from "./MentionChip";

// The terminal interface folds the same way, in interfaces/tui/blocks.py.
const OPEN_LINES = 15;
const OPEN_LENGTH = 2000;
const EDGE_LINES = 5;
const EDGE_LENGTH = 500;
const NONE: Mention[] = [];

function withReferences(text: string, mentions: Mention[], presets: string[]) {
  return mentionParts(text, mentions, presets).map((part, index) => {
    if (typeof part === "string") return part;
    if ("path" in part) return <span className="prompt-reference" key={`${part.path}-${index}`}>{part.path}</span>;
    return <MentionChip mention={part} key={`${part.name}-${index}`} />;
  });
}

/**
 * What the person wrote. A long text, such as a pasted log, shows its beginning
 * and end: the question is in one of them.
 */
export function SentText({ text, id, mentions = NONE }: {
  text: string; id?: string;
  /** What the agent was told about those the text names. */
  mentions?: Mention[];
}) {
  const tr = useT();
  const presets = useContext(WorksContext)?.mentions?.works.map(({ name }) => name) ?? [];
  const shown = (part: string) => withReferences(part, mentions, presets);
  const [open, setOpen] = useState(false);
  const reveal = useContext(RevealCallContext);
  const quoted = reveal?.quote && id && reveal.tocId === id ? reveal.request : 0;
  useEffect(() => { if (quoted) setOpen(true); }, [quoted]);
  const lines = text.split("\n");
  if (lines.length <= OPEN_LINES && text.length <= OPEN_LENGTH) {
    return <p className="msg-body">{shown(text)}</p>;
  }
  const toggle = <button type="button" className="msg-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
    {tr(open ? "web.message_less" : "web.message_more")}
  </button>;
  if (open) return <div className="msg-body">{shown(text)}{toggle}</div>;
  return <div className="msg-body">
    {shown(lines.slice(0, EDGE_LINES).join("\n").slice(0, EDGE_LENGTH))}
    {toggle}
    {shown(lines.slice(-EDGE_LINES).join("\n").slice(-EDGE_LENGTH))}
  </div>;
}
