import { ArrowBendDownLeft, ArrowsInLineVertical, ArrowsOutLineVertical } from "@phosphor-icons/react";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { memo, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent } from "react";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { Icon } from "../ui/Icon";
import { cjkStrong } from "./cjkStrong";
import { useCodeWrap } from "./codeWrap";
import { headingSlug, isPicture, parseFileLink, parseFileReference, type FileReference } from "./fileRef";
import { languageForFence, useHighlight } from "./highlight";
import { useFileContext, useOpenFile } from "./openFile";
import { useT } from "../../i18n";

type MarkdownChunk =
  | { type: "code"; lang?: string; text: string }
  | { type: "html"; html: string }
  | { type: "text"; text: string };

const HTML_CACHE_LIMIT = 500;
const htmlCache = new Map<string, string>();
marked.use({ extensions: [cjkStrong] });
const baseRenderer = new marked.Renderer();
const markdownRenderer = new marked.Renderer();

function escapeAttr(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** An address written as code, as models do with the page of a server they started. */
function webAddress(url: string, content: string): string {
  return `<a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer">${content}</a>`;
}

markdownRenderer.codespan = function (token) {
  const html = baseRenderer.codespan.call(this, token);
  const ref = parseFileReference(token.text);
  if (!ref) return !linkDepth && /^https?:\/\/[^\s/]\S*$/i.test(token.text) ? webAddress(token.text, html) : html;
  const lineAttr = ref.line !== undefined ? ` data-file-line="${ref.line}"` : "";
  return html.replace(
    /^<code>/,
    `<code class="md-file-ref" data-file-path="${escapeAttr(ref.path)}"${lineAttr}>`,
  );
};

/** The mark of a task as text: a form field would be cut out with the rest of the forms. */
markdownRenderer.checkbox = ({ checked }) => `<span class="task-check">${checked ? "☑" : "☐"}</span> `;

/** Links around what is being written, because one cannot hold another. */
let linkDepth = 0;

/** The page loads nothing from elsewhere, so a picture on the web is a link to it. */
function webPicture(href: string, text: string): string {
  const name = escapeAttr(text || href);
  return linkDepth ? name
    : `<a href="${escapeAttr(href)}" target="_blank" rel="noopener noreferrer">${name}</a>`;
}

/** A picture in the project is drawn once the server found it; until then its name stands for it. */
markdownRenderer.image = function (token) {
  if (/^https?:/i.test(token.href)) return webPicture(token.href, token.text);
  if (/^(?:data:|\/api\/)/i.test(token.href)) return baseRenderer.image.call(this, token);
  const ref = parseFileLink(token.href);
  const name = token.text || ref?.path.replace(/^\.\//, "") || "";
  if (!ref) return name && `<em>${escapeAttr(name)}</em>`;
  return `<span class="md-picture" data-picture-path="${escapeAttr(ref.path)}"><em>${escapeAttr(name)}</em></span>`;
};

/** A file opens in the side panel. Its address would lead out of the conversation, to a page that does not exist. */
function fileLink(ref: FileReference, content: string): string {
  const line = ref.line === undefined ? "" : ` data-file-line="${ref.line}"`;
  return `<a href="#" title="${escapeAttr(ref.path.replace(/^\.\//, ""))}" data-file-path="${escapeAttr(ref.path)}"${line}>${content}</a>`;
}

/** A web address opens beside the console: following it here would leave the conversation. */
markdownRenderer.link = function (token) {
  const ref = parseFileLink(token.href);
  linkDepth += 1;
  const html = ref ? fileLink(ref, this.parser.parseInline(token.tokens)) : baseRenderer.link.call(this, token);
  linkDepth -= 1;
  return /^https?:/i.test(token.href) ? html.replace(/^<a /, '<a target="_blank" rel="noopener noreferrer" ') : html;
};

const ALLOWED_URI_REGEXP = /^(?:(?:(?:f|ht)tps?|mailto|tel|callto|sms|cid|xmpp):|[^a-z]|[a-z+.-]+(?:[^a-z+.:-]|$))/i;

/** Pictures and links written as HTML, as many README files have them, mean files too. */
function pointToFiles(node: Element) {
  const picture = node.nodeName === "IMG";
  if (node.hasAttribute("data-file-path") || (!picture && node.nodeName !== "A")) return;
  const ref = parseFileLink(node.getAttribute(picture ? "src" : "href") ?? "");
  if (!ref || (picture && node.getAttribute("src")?.startsWith("data:"))) return;
  if (picture) node.removeAttribute("src"); else node.setAttribute("href", "#");
  node.setAttribute(picture ? "data-picture-path" : "data-file-path", ref.path);
}

const purifier = DOMPurify();
purifier.addHook("afterSanitizeAttributes", pointToFiles);

function sanitizeHtml(html: string): string {
  return purifier.sanitize(html, {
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

/** Code fences with at least this many lines show their line count and a header collapse toggle. */
const COLLAPSE_MIN_LINES = 25;
/** Lines kept visible with a bottom fade while a long code block is collapsed. */
const COLLAPSE_PREVIEW_LINES = 6;

const CodeBlock = memo(function CodeBlock({ code, lang }: { code: string; lang?: string }) {
  const tr = useT();
  const { copied, copy } = useCopyFeedback(2000);
  // A block's own wrap switch lasts while it is on screen; until used, the block follows the setting.
  const setting = useCodeWrap();
  const [ownWrap, setOwnWrap] = useState<boolean>();
  const [collapsed, setCollapsed] = useState(false);
  const wrap = ownWrap ?? setting;

  const rawLines = useMemo(() => (code ? code.replace(/\n$/, "").split("\n") : []), [code]);
  const lineCount = rawLines.length;
  const collapsible = lineCount >= COLLAPSE_MIN_LINES;
  const grammar = languageForFence(lang);
  const tokens = useHighlight(code, grammar);
  const shownTokens = collapsed && tokens ? tokens.slice(0, COLLAPSE_PREVIEW_LINES) : tokens;
  const shownCode = collapsed ? rawLines.slice(0, COLLAPSE_PREVIEW_LINES).join("\n") : code;
  const hiddenLines = Math.max(1, lineCount - COLLAPSE_PREVIEW_LINES);
  const label = lang?.trim().split(/\s+/)[0] || "";
  const copyLabel = copied ? tr("web.copied") : tr("web.copy_code");
  const foldLabel = tr(collapsed ? "web.code.expand" : "web.code.collapse");

  return (
    <div className={`code-block${collapsed ? " collapsed" : ""}`}>
      <div className="code-header">
        <span className="code-meta">
          {label && <span className="code-lang">{label}</span>}
          {collapsible && <span className="code-lines">{tr("web.n_lines", { count: lineCount })}</span>}
        </span>
        <span className="code-actions">
          {collapsible && <button type="button" className={`icon-button code-collapse${collapsed ? " on" : ""}`}
            onClick={() => setCollapsed((value) => !value)} aria-expanded={!collapsed}
            aria-label={foldLabel} data-tip={foldLabel}>
            {collapsed
              ? <ArrowsOutLineVertical size={13} aria-hidden="true" />
              : <ArrowsInLineVertical size={13} aria-hidden="true" />}
          </button>}
          {!collapsed && <button type="button" className={`icon-button code-wrap${wrap ? " on" : ""}`}
            onClick={() => setOwnWrap(!wrap)} aria-pressed={wrap} aria-label={tr("web.code.wrap")}
            data-tip={tr("web.code.wrap")}>
            <ArrowBendDownLeft size={13} aria-hidden="true" />
          </button>}
          <button
            type="button"
            className={`copy-button${copied ? " copied" : ""}`}
            onClick={() => void copy(code)}
            data-tip={copyLabel}
            aria-label={copyLabel}
          >
            <Icon name={copied ? "check" : "copy"} size={13} />
          </button>
        </span>
      </div>
      <pre className={wrap ? "wrap" : undefined}><code>{shownTokens
        ? shownTokens.map((line, index) => <span key={index} className="code-line">
          {line.map((token, at) => <span key={at} className="cv-tok" style={token.style as CSSProperties}>{token.content}</span>)}
          {index < shownTokens.length - 1 ? "\n" : ""}
        </span>)
        : shownCode}</code></pre>
      {collapsed && <button type="button" className="code-expand-bar" onClick={() => setCollapsed(false)}>
        <Icon name="chevDown" size={12} />
        {tr("web.code.show_more", { count: hiddenLines })}
      </button>}
    </div>
  );
});

/** Puts the picture where its name stands. One that cannot be loaded leaves the name. */
function drawPicture(node: HTMLElement, path: string, url: string) {
  if (node instanceof HTMLImageElement) {
    if (!node.hasAttribute("src")) node.src = url;
    node.setAttribute("data-file-path", path);
    return;
  }
  if (node.querySelector("img")) return;
  const name = node.textContent ?? "";
  const picture = document.createElement("img");
  picture.alt = name;
  picture.title = path;
  picture.onerror = () => { node.textContent = name; };
  picture.src = url;
  node.replaceChildren(picture);
  node.setAttribute("data-file-path", path);
}

function fragment(href: string): string {
  try { return decodeURIComponent(href.slice(1)).toLowerCase(); } catch { return href.slice(1).toLowerCase(); }
}

/** Follows a link to a part of the same text. */
function goToHeading(link: Element) {
  const wanted = fragment(link.getAttribute("href") ?? "");
  const headings = link.closest(".markdown-body")?.querySelectorAll("h1, h2, h3, h4, h5, h6") ?? [];
  [...headings].find((heading) => headingSlug(heading.textContent ?? "") === wanted)?.scrollIntoView({ block: "start" });
}

const HtmlChunk = memo(function HtmlChunk({ html }: { html: string }) {
  const openFile = useOpenFile();
  const { resolve, requestResolve, pictureUrl } = useFileContext();
  const containerRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const root = containerRef.current;
    if (!root) return;
    for (const node of root.querySelectorAll<HTMLElement>("code[data-file-path], a[data-file-path]")) {
      const rawPath = node.getAttribute("data-file-path");
      const resolved = openFile && rawPath ? resolve(rawPath) : null;
      if (typeof resolved === "string") node.setAttribute("data-file-resolvable", "true");
      else node.removeAttribute("data-file-resolvable");
      if (resolved === undefined && rawPath) requestResolve?.(rawPath);
    }
    if (!pictureUrl) return;
    for (const node of root.querySelectorAll<HTMLElement>("[data-picture-path]")) {
      const rawPath = node.getAttribute("data-picture-path") ?? "";
      if (!isPicture(rawPath)) continue;
      const resolved = resolve(rawPath);
      if (typeof resolved === "string") drawPicture(node, resolved, pictureUrl(resolved));
      else if (resolved === undefined) requestResolve?.(rawPath);
    }
  }, [html, openFile, resolve, requestResolve, pictureUrl]);

  const handleClick = (event: MouseEvent<HTMLDivElement>) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const part = target.closest('a[href^="#"]:not([data-file-path])');
    if (part) { event.preventDefault(); goToHeading(part); return; }
    const node = target.closest("[data-file-path]");
    if (!node) return;
    if (node instanceof HTMLAnchorElement) event.preventDefault();
    const rawPath = node.getAttribute("data-file-path") ?? "";
    const resolved = node.hasAttribute("data-picture-path") ? rawPath : resolve(rawPath);
    const line = node.getAttribute("data-file-line");
    if (typeof resolved === "string") openFile?.(resolved, line ? Number(line) : undefined);
  };

  return (
    <div
      ref={containerRef}
      className="markdown-chunk"
      onClick={handleClick}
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
