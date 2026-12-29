import { Fragment, type CSSProperties, type ReactNode } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { ContextItem } from "../../types";
import { useHighlight } from "../code/highlight";

/** Longer JSON is shown without colors, which would hold up the page. */
const COLOR_LIMIT = 64_000;

/** What an item sends: the fields around it, its text as it goes out, and its pictures. */
export function ItemContent({ item, sessionId, highlight }: {
  item: ContextItem; sessionId?: string; highlight?: string;
}) {
  const tr = useT();
  const pictures = item.pictures ?? [];
  const empty = !item.content && pictures.length === 0;
  return <div className="ctx-content">
    {item.unsent ? <p className="hint">{tr("web.context.unsent")}</p> : null}
    {item.frame ? <div className="ctx-frame">{item.frame}</div> : null}
    {item.content ? <ContentBody text={item.content} prose={item.prose} highlight={highlight} /> : null}
    {pictures.map((picture) => <Picture key={picture.attachment ?? picture.artifact} picture={picture}
      sessionId={sessionId} />)}
    {empty ? <p className="hint">{tr("web.context.no_content")}</p> : null}
  </div>;
}

function Picture({ picture, sessionId }: {
  picture: NonNullable<ContextItem["pictures"]>[number]; sessionId?: string;
}) {
  const tr = useT();
  const id = picture.attachment ?? picture.artifact ?? "";
  if (!sessionId) return <p className="hint">{id}</p>;
  const full = picture.attachment ? api.attachmentUrl(sessionId, id) : api.artifactUrl(sessionId, id);
  const small = picture.attachment ? api.attachmentThumbnailUrl(sessionId, id) : full;
  return <figure className="ctx-picture">
    {picture.text ? <figcaption>{picture.text}</figcaption> : null}
    <a href={full} target="_blank" rel="noopener noreferrer" title={tr("web.tool.image_open")}>
      <img src={small} alt={id} loading="lazy" />
    </a>
  </figure>;
}

/** `text` with every case-insensitive hit of `needle` marked. */
export function marked(text: string, needle?: string): ReactNode {
  if (!needle) return text;
  const lower = text.toLowerCase();
  const out: ReactNode[] = [];
  let from = 0;
  for (let at = lower.indexOf(needle); at >= 0; at = lower.indexOf(needle, at + needle.length)) {
    if (at > from) out.push(text.slice(from, at));
    out.push(<mark key={at} className="ctx-mark">{text.slice(at, at + needle.length)}</mark>);
    from = at + needle.length;
  }
  if (!out.length) return text;
  if (from < text.length) out.push(text.slice(from));
  return out;
}

const looksLikeJson = (text: string) => /^\s*[[{]/.test(text);
const TAG = /(<\/?[A-Za-z][\w:.-]*(?:\s[^<>\n]*)?\/?>)/g;

/** Wrapper tags such as `<MEMORY_CONTEXT>` dimmed, the text between them as is. */
function tagged(line: string, needle?: string): ReactNode {
  const parts = line.split(TAG);
  return parts.length === 1 ? marked(line, needle) : parts.map((part, index) => index % 2 ? <span key={index} className="ctx-tag">{marked(part, needle)}</span> : <Fragment key={index}>{marked(part, needle)}</Fragment>);
}

/**
 * An item's content exactly as sent, only colored: JSON by its grammar; other
 * text with wrapper tags dimmed and Markdown headings and fences tinted.
 */
export function ContentBody({ text, prose, highlight }: { text: string; prose?: boolean; highlight?: string }) {
  const json = looksLikeJson(text);
  const tokens = useHighlight(text, json && text.length <= COLOR_LIMIT ? "json" : undefined);
  const lines = text.split("\n");
  let fenced = false;
  const body = lines.map((line, index) => {
    const tokenLine = tokens?.[index];
    let content: ReactNode;
    if (tokenLine?.length) {
      content = tokenLine.map((token, at) => <span key={at} className="cv-tok" style={token.style as CSSProperties}>{marked(token.content, highlight)}</span>);
    } else if (json) {
      content = marked(line, highlight);
    } else {
      const fence = /^\s*```/.test(line);
      const inside = fenced || fence;
      if (fence) fenced = !fenced;
      if (inside) content = <span className="ctx-md-code">{marked(line, highlight)}</span>;
      else if (/^#{1,6}\s/.test(line)) content = <span className="ctx-md-head">{marked(line, highlight)}</span>;
      else content = tagged(line, highlight);
    }
    return <Fragment key={index}>{content}{index < lines.length - 1 ? "\n" : null}</Fragment>;
  });
  return <pre className={prose && !json ? "prose" : undefined}>{body}</pre>;
}
