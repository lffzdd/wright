import type { Element, ElementContent } from "hast";
import { createContext, useContext, useEffect, useState, type ComponentProps, type MouseEvent } from "react";
import type { Components, ExtraProps } from "react-markdown";
import { FencedBlock } from "./FencedBlock";
import { Formula } from "./Formula";
import { headingSlug, isPicture, parseFileLink, parseFileReference, type FileReference } from "./fileRef";
import { useFileContext, useOpenFile } from "./openFile";

type Props<Tag extends keyof React.JSX.IntrinsicElements> = ComponentProps<Tag> & ExtraProps;

/** Whether this stands in a link. One link cannot hold another, and a click on it means the outer one. */
const InsideLink = createContext(false);

const isWeb = (href: string) => /^https?:/i.test(href);

/** Where a path leads: the verified file, null for none, undefined until the server has answered. */
function useResolved(path: string | undefined, wanted: boolean): string | null | undefined {
  const { resolve, requestResolve } = useFileContext();
  // Asked again whenever the answers change: the conversation forgets them all when it moves on.
  useEffect(() => {
    if (path !== undefined && wanted && resolve(path) === undefined) requestResolve?.(path);
  }, [path, wanted, resolve, requestResolve]);
  return path !== undefined && wanted ? resolve(path) : null;
}

/** What makes an element open a file of the project in the side panel. */
function useFileTarget(ref: FileReference | null) {
  const openFile = useOpenFile();
  const resolved = useResolved(ref?.path, openFile !== null);
  if (!ref) return {};
  return {
    "data-file-path": ref.path,
    "data-file-line": ref.line,
    "data-file-resolvable": typeof resolved === "string" ? "true" : undefined,
    onClick: (event: MouseEvent) => {
      event.preventDefault();
      if (typeof resolved === "string") openFile?.(resolved, ref.line);
    },
  };
}

function WebLink({ href, children }: { href: string; children: React.ReactNode }) {
  return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
}

function fragment(href: string): string {
  try { return decodeURIComponent(href.slice(1)); } catch { return href.slice(1); }
}

/** Follows a link to a part of the same text: a footnote, a place it names, or a heading. */
function goToPart(link: HTMLAnchorElement) {
  const wanted = fragment(link.getAttribute("href") ?? "");
  const body = link.closest(".markdown-body");
  const named = [...body?.querySelectorAll("[id]") ?? []]
    .find(({ id }) => id === wanted || id === `user-content-${wanted}`);
  const headings = [...body?.querySelectorAll("h1, h2, h3, h4, h5, h6") ?? []];
  const target = named ?? headings.find((node) => headingSlug(node.textContent ?? "") === wanted.toLowerCase());
  target?.scrollIntoView({ block: "start" });
}

/** A file opens in the side panel. Its address would lead out of the conversation, to a page that does not exist. */
function FileLink({ file, children }: { file: FileReference; children: React.ReactNode }) {
  return <a href="#" title={file.path.replace(/^\.\//, "")} {...useFileTarget(file)}>{children}</a>;
}

function Link({ href = "", children, id, className, "aria-label": label }: Props<"a">) {
  const file = parseFileLink(href);
  const content = <InsideLink value>{children}</InsideLink>;
  if (file) return <FileLink file={file}>{content}</FileLink>;
  // A web address opens beside the console: following it here would leave the conversation.
  if (isWeb(href)) return <WebLink href={href}>{content}</WebLink>;
  if (!href.startsWith("#")) return <a href={href || undefined} id={id}>{content}</a>;
  return <a href={href} id={id} className={className} aria-label={label}
    onClick={(event) => { event.preventDefault(); goToPart(event.currentTarget); }}>{content}</a>;
}

/** Code that names a file opens it; an address written as code is a link, as models do with a server they started. */
function InlineCode({ children }: { children?: React.ReactNode }) {
  const text = typeof children === "string" ? children : "";
  const inside = useContext(InsideLink);
  const file = inside ? null : parseFileReference(text);
  const target = useFileTarget(file);
  if (file) return <code className="md-file-ref" {...target}>{children}</code>;
  const code = <code>{children}</code>;
  return !inside && /^https?:\/\/[^\s/]\S*$/i.test(text) ? <WebLink href={text}>{code}</WebLink> : code;
}

function CodeOrFormula({ children, className = "" }: Props<"code">) {
  if (className === "formula-unfinished") return <span className="formula display as-written">{children}</span>;
  if (!className.startsWith("formula-") || typeof children !== "string") return <InlineCode>{children}</InlineCode>;
  return <Formula tex={children} display={className === "formula-display"} />;
}

/** A picture in the project is drawn once the server found it; until then its name stands for it. */
function ProjectPicture({ file, name, sized, ...size }: {
  file: FileReference; name: string; sized: boolean; width?: number | string; height?: number | string;
}) {
  const openFile = useOpenFile();
  const { pictureUrl } = useFileContext();
  const inside = useContext(InsideLink);
  const resolved = useResolved(file.path, pictureUrl !== undefined && isPicture(file.path));
  const [broken, setBroken] = useState<string>();
  if (!pictureUrl || typeof resolved !== "string" || broken === resolved) return name ? <em>{name}</em> : null;
  // A document that gives its picture a size places it itself, such as a logo at the top.
  return <span className={sized ? undefined : "md-picture"}>
    <img {...size} src={pictureUrl(resolved)} alt={name} title={resolved} onError={() => setBroken(resolved)}
      onClick={inside ? undefined : () => openFile?.(resolved, file.line)} />
  </span>;
}

function Picture({ src, alt = "", title, width, height }: Props<"img">) {
  const inside = useContext(InsideLink);
  const address = typeof src === "string" ? src : "";
  // The page loads nothing from elsewhere, so a picture on the web is a link to it.
  if (isWeb(address)) return inside ? <>{alt || address}</> : <WebLink href={address}>{alt || address}</WebLink>;
  if (/^(?:data:|\/api\/)/i.test(address)) return <img src={address} alt={alt} title={title} width={width} height={height} />;
  const file = parseFileLink(address);
  if (!file) return alt ? <em>{alt}</em> : null;
  return <ProjectPicture file={file} name={alt || file.path.replace(/^\.\//, "")}
    sized={width !== undefined || height !== undefined} width={width} height={height} />;
}

const textOf = (node: ElementContent): string => {
  if (node.type === "text") return node.value;
  return node.type === "element" ? node.children.map(textOf).join("") : "";
};

function fenceLanguage(code: Element): string | undefined {
  const names = code.properties.className;
  const name = Array.isArray(names) ? names.map(String).find((item) => item.startsWith("language-")) : undefined;
  return name?.slice("language-".length);
}

/** Every block of code, at the top or in a list, gets its colors and its buttons. */
function Pre({ node, children }: Props<"pre">) {
  const code = node?.children.find((child) => child.type === "element" && child.tagName === "code");
  if (code?.type !== "element") return <pre>{children}</pre>;
  return <FencedBlock code={textOf(code).replace(/\n$/, "")} lang={fenceLanguage(code)} />;
}

/** The mark of a task as text: it cannot be ticked here. */
function TaskMark({ checked }: Props<"input">) {
  return <span className="task-check">{checked ? "☑" : "☐"}</span>;
}

function Table({ children }: Props<"table">) {
  return <div className="table-scroll"><table>{children}</table></div>;
}

/** A cell with a sentence in it keeps a readable width; columns of numbers would squeeze it to a few letters. */
function Cell({ node, children, ...props }: Props<"td">) {
  const long = node !== undefined && textOf(node).length > 12;
  return <td {...props} className={long ? "long" : undefined}>{children}</td>;
}

export const MARKDOWN_ELEMENTS: Components = {
  a: Link, code: CodeOrFormula, img: Picture, input: TaskMark, pre: Pre, table: Table, td: Cell,
};
