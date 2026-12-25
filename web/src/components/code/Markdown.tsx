import { ArrowBendDownLeft, Check, Copy } from "@phosphor-icons/react";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { memo, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent } from "react";
import { useCodeWrap } from "./codeWrap";
import { parseFileReference } from "./fileRef";
import { languageForFence, useHighlight } from "./highlight";
import { useFileContext, useOpenFile } from "./openFile";
import { useT } from "../../i18n";

type MarkdownChunk =
  | { type: "code"; lang?: string; text: string }
  | { type: "html"; html: string }
  | { type: "text"; text: string };

const HTML_CACHE_LIMIT = 500;
const htmlCache = new Map<string, string>();
const baseRenderer = new marked.Renderer();
const markdownRenderer = new marked.Renderer();

function escapeAttr(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

markdownRenderer.codespan = function (token) {
  const html = baseRenderer.codespan.call(this, token);
  const ref = parseFileReference(token.text);
  if (!ref) return html;
  const lineAttr = ref.line !== undefined ? ` data-file-line="${ref.line}"` : "";
  return html.replace(
    /^<code>/,
    `<code class="md-file-ref" data-file-path="${escapeAttr(ref.path)}"${lineAttr}>`,
  );
};

/** The mark of a task as text: a form field would be cut out with the rest of the forms. */
markdownRenderer.checkbox = ({ checked }) => `<span class="task-check">${checked ? "☑" : "☐"}</span> `;

/** A picture beside the file has no address here, so its name stands for it. */
markdownRenderer.image = function (token) {
  if (/^(?:https?:|data:|\/api\/)/i.test(token.href)) return baseRenderer.image.call(this, token);
  return token.text ? `<em>${escapeAttr(token.text)}</em>` : "";
};

/** A web address opens beside the console: following it here would leave the conversation. */
markdownRenderer.link = function (token) {
  const html = baseRenderer.link.call(this, token);
  return /^https?:/i.test(token.href) ? html.replace(/^<a /, '<a target="_blank" rel="noopener noreferrer" ') : html;
};

const ALLOWED_URI_REGEXP = /^(?:(?:(?:f|ht)tps?|mailto|tel|callto|sms|cid|xmpp|file):|[^a-z]|[a-z+.-]+(?:[^a-z+.:-]|$))/i;

function sanitizeHtml(html: string): string {
  return DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true },
    ALLOWED_URI_REGEXP,
    ADD_ATTR: ["data-file-path", "data-file-line", "target"],
    FORBID_TAGS: ["style", "iframe", "object", "embed", "form", "input", "button", "script"],
    FORBID_ATTR: ["style"],
  });
}

function parseBlockHtml(raw: string, breaks: boolean): string {
  const key = breaks ? raw : `document\n${raw}`;
  const cached = htmlCache.get(key);
  if (cached !== undefined) {
    htmlCache.delete(key);
    htmlCache.set(key, cached);
    return cached;
  }
  const html = sanitizeHtml(
    marked.parse(raw, { async: false, gfm: true, breaks, renderer: markdownRenderer }) as string,
  );
  if (htmlCache.size >= HTML_CACHE_LIMIT) {
    const oldest = htmlCache.keys().next().value;
    if (oldest !== undefined) htmlCache.delete(oldest);
  }
  htmlCache.set(key, html);
  return html;
}

/** `breaks` keeps the line ends of a chat message; a file wraps its own lines at some width instead. */
export function markdownChunks(content: string, breaks = true): MarkdownChunk[] {
  if (!content) return [];
  try {
    const tokens = marked.lexer(content);
    const result: MarkdownChunk[] = [];
    const hasLinks = tokens.links && Object.keys(tokens.links).length > 0;

    if (hasLinks) {
      let buffer = "";
      const flush = () => {
        if (!buffer) return;
        const html = parseBlockHtml(buffer, breaks);
        if (html) result.push({ type: "html", html });
        buffer = "";
      };
      for (const token of tokens) {
        if (token.type === "code") {
          flush();
          result.push({ type: "code", lang: token.lang, text: token.text });
        } else {
          buffer += token.raw;
        }
      }
      flush();
      return result;
    }

    for (const token of tokens) {
      if (token.type === "code") {
        result.push({ type: "code", lang: token.lang, text: token.text });
      } else if (token.type !== "space") {
        const html = parseBlockHtml(token.raw, breaks);
        if (html) result.push({ type: "html", html });
      }
    }
    return result;
  } catch {
    return [{ type: "text", text: content }];
  }
}

const CodeBlock = memo(function CodeBlock({ code, lang }: { code: string; lang?: string }) {
  const tr = useT();
  const [copied, setCopied] = useState(false);
  // A block's own wrap switch lasts while it is on screen; until used, the block follows the setting.
  const setting = useCodeWrap();
  const [ownWrap, setOwnWrap] = useState<boolean>();
  const wrap = ownWrap ?? setting;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Ignore clipboard write failures
    }
  };

  const grammar = languageForFence(lang);
  const tokens = useHighlight(code, grammar);
  const label = lang?.trim().split(/\s+/)[0] || "";
  const copyLabel = copied ? tr("web.copied") : tr("web.copy_code");

  return (
    <div className="code-block">
      <div className="code-header">
        <span className="code-lang">{label}</span>
        <span className="code-actions">
          <button type="button" className={`icon-button code-wrap${wrap ? " on" : ""}`} onClick={() => setOwnWrap(!wrap)}
            aria-pressed={wrap} aria-label={tr("web.code.wrap")} title={tr("web.code.wrap")}>
            <ArrowBendDownLeft size={13} aria-hidden="true" />
          </button>
          <button
            type="button"
            className={`copy-button${copied ? " copied" : ""}`}
            onClick={handleCopy}
            title={copyLabel}
            aria-label={copyLabel}
          >
            {copied ? <Check size={13} /> : <Copy size={13} />}
          </button>
        </span>
      </div>
      <pre className={wrap ? "wrap" : undefined}><code>{tokens
        ? tokens.map((line, index) => <span key={index} className="code-line">
          {line.map((token, at) => <span key={at} className="cv-tok" style={token.style as CSSProperties}>{token.content}</span>)}
          {index < tokens.length - 1 ? "\n" : ""}
        </span>)
        : code}</code></pre>
    </div>
  );
});

const HtmlChunk = memo(function HtmlChunk({ html }: { html: string }) {
  const openFile = useOpenFile();
  const { resolve, requestResolve } = useFileContext();
  const containerRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const root = containerRef.current;
    if (!root) return;
    const nodes = root.querySelectorAll<HTMLElement>("code[data-file-path]");
    for (const node of nodes) {
      const rawPath = node.getAttribute("data-file-path");
      if (!openFile || !rawPath) {
        node.removeAttribute("data-file-resolvable");
        continue;
      }
      const resolved = resolve(rawPath);
      if (typeof resolved === "string") {
        node.setAttribute("data-file-resolvable", "true");
      } else {
        node.removeAttribute("data-file-resolvable");
        if (resolved === undefined) requestResolve?.(rawPath);
      }
    }
    if (!openFile) return;
    const anchors = root.querySelectorAll<HTMLAnchorElement>("a[href]");
    for (const anchor of anchors) {
      const href = anchor.getAttribute("href");
      const ref = href ? parseFileReference(href) : null;
      if (ref && resolve(ref.path) === undefined) {
        requestResolve?.(ref.path);
      }
    }
  }, [html, openFile, resolve, requestResolve]);

  const handleClick = (event: MouseEvent<HTMLDivElement>) => {
    if (!openFile) return;
    const target = event.target;
    if (!(target instanceof Element)) return;

    const codeRef = target.closest("[data-file-path]");
    if (codeRef) {
      const rawPath = codeRef.getAttribute("data-file-path");
      if (!rawPath) return;
      const resolved = resolve(rawPath);
      if (typeof resolved !== "string") return;
      const rawLine = codeRef.getAttribute("data-file-line");
      const line = rawLine ? Number(rawLine) : undefined;
      openFile(resolved, line);
      return;
    }

    const anchor = target.closest("a[href]");
    if (!anchor) return;
    const href = anchor.getAttribute("href");
    if (!href) return;
    const ref = parseFileReference(href);
    if (!ref) return;
    event.preventDefault();
    const resolved = resolve(ref.path);
    if (typeof resolved === "string") openFile(resolved, ref.line);
  };

  return (
    <div
      ref={containerRef}
      className="markdown-chunk"
      onClick={openFile ? handleClick : undefined}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
});

export const MarkdownContent = memo(function MarkdownContent({ content, breaks = true }: {
  content: string; breaks?: boolean;
}) {
  const chunks = useMemo(() => markdownChunks(content, breaks), [content, breaks]);
  const openFile = useOpenFile();

  if (!content) return null;

  return (
    <div className="markdown-body" data-can-open={openFile ? "true" : undefined}>
      {chunks.map((chunk, index) => {
        if (chunk.type === "code") {
          return <CodeBlock key={`code-${index}`} code={chunk.text} lang={chunk.lang} />;
        }
        if (chunk.type === "text") {
          return <p key={`text-${index}`} className="markdown-fallback">{chunk.text}</p>;
        }
        return <HtmlChunk key={`html-${index}`} html={chunk.html} />;
      })}
    </div>
  );
});
