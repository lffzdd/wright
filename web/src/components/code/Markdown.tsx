import { memo, useMemo, type ReactNode } from "react";
import markdownToReact, { type Options } from "react-markdown";
import rehypeRaw from "rehype-raw";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import remarkBreaks from "remark-breaks";
import remarkCjkFriendly from "remark-cjk-friendly";
import remarkGfm from "remark-gfm";
import remend from "remend";
import { useT } from "../../i18n";
import { FencedBlock } from "./FencedBlock";
import { parseFileLink } from "./fileRef";
import { GFM_OPTIONS, markdownBlocks } from "./markdownBlocks";
import { MARKDOWN_ELEMENTS } from "./markdownElements";
import { useOpenFile } from "./openFile";
import { FORMULA_CLASSES, remarkFormula } from "./remarkFormula";
import { remarkPlainAddress } from "./remarkPlainAddress";

const COMMON_PLUGINS = [[remarkGfm, GFM_OPTIONS], remarkCjkFriendly, remarkPlainAddress] satisfies Options["remarkPlugins"];
const PLUGINS: Options["remarkPlugins"] = [...COMMON_PLUGINS, [remarkFormula, { brackets: false }]];
const CHAT_PLUGINS: Options["remarkPlugins"] = [...COMMON_PLUGINS, [remarkFormula, { brackets: true }], remarkBreaks];

/** HTML in a text keeps what GitHub keeps. Addresses are judged by `safeUrl`, which knows the files of a project. */
const SCHEMA: typeof defaultSchema = {
  ...defaultSchema, protocols: {}, tagNames: defaultSchema.tagNames?.filter((name) => name !== "source"),
  attributes: { ...defaultSchema.attributes, code: [["className", /^language-./, ...FORMULA_CLASSES]] },
};
const HTML_PLUGINS: Options["rehypePlugins"] = [rehypeRaw, [rehypeSanitize, SCHEMA]];
const HAS_HTML = /<[a-z!/]/i;

const SAFE_URL = /^(?:https?:|mailto:|tel:|#|\/api\/)/i;

/** Drops an address that would run or lead somewhere unexpected; a file's address is kept for the side panel. */
function safeUrl(url: string, key: string): string {
  if (SAFE_URL.test(url) || parseFileLink(url)) return url;
  return key === "src" && /^data:image\//i.test(url) ? url : "";
}

/** What has been drawn, by its text: the blocks above the end of a growing answer, and answers scrolled back to. */
const CACHE_LIMIT = 500;
const cache = new Map<string, ReactNode>();

function draw(text: string, breaks: boolean, footnoteLabel: string): ReactNode {
  try {
    return markdownToReact({
      children: text, components: MARKDOWN_ELEMENTS, urlTransform: safeUrl,
      remarkPlugins: breaks ? CHAT_PLUGINS : PLUGINS, rehypePlugins: HAS_HTML.test(text) ? HTML_PLUGINS : undefined,
      remarkRehypeOptions: { footnoteLabel },
    });
  } catch {
    return <p className="markdown-fallback">{text}</p>;
  }
}

function drawCached(text: string, breaks: boolean, footnoteLabel: string): ReactNode {
  const key = `${breaks ? "chat" : "document"}\n${footnoteLabel}\n${text}`;
  const drawn = cache.get(key) ?? draw(text, breaks, footnoteLabel);
  cache.delete(key);
  cache.set(key, drawn);
  const oldest = cache.keys().next().value;
  if (cache.size > CACHE_LIMIT && oldest !== undefined) cache.delete(oldest);
  return drawn;
}

/** Ends what the model has begun but not finished, so its marks do not show until the rest has come. */
const finish = (text: string) => remend(text, {
  linkMode: "text-only", singleTilde: false, comparisonOperators: false, katex: false, inlineKatex: false,
});

const TextBlock = memo(function TextBlock({ text, breaks }: { text: string; breaks: boolean }) {
  const footnoteLabel = useT()("web.footnotes");
  const content = useMemo(() => drawCached(text, breaks, footnoteLabel), [text, breaks, footnoteLabel]);
  return <div className="markdown-chunk">{content}</div>;
});

/**
 * `breaks` keeps the line ends of a chat message; a file wraps its own lines at some width instead.
 * `streaming` says that the end of the text is still being written.
 */
export const MarkdownContent = memo(function MarkdownContent({ content, breaks = true, streaming = false }: {
  content: string; breaks?: boolean; streaming?: boolean;
}) {
  const blocks = useMemo(() => markdownBlocks(content, breaks), [content, breaks]);
  const openFile = useOpenFile();

  if (!content) return null;

  return <div className="markdown-body" data-can-open={openFile ? "true" : undefined}>
    {blocks.map((block, index) => {
      if (block.code !== undefined) {
        return <FencedBlock key={`code-${index}`} code={block.code} lang={block.lang} closed={block.closed} />;
      }
      const growing = streaming && index === blocks.length - 1;
      return <TextBlock key={`text-${index}`} text={growing ? finish(block.text) : block.text} breaks={breaks} />;
    })}
  </div>;
});
