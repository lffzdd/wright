import { ArrowBendDownLeft, ArrowsInLineVertical, ArrowsOutLineVertical } from "@phosphor-icons/react";
import { memo, useContext, useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { useCopyFeedback } from "../../app/useCopyFeedback";
import { useT } from "../../i18n";
import { holdsQuoted } from "../quote/findQuote";
import { RevealCallContext } from "../timeline/revealCall";
import { Icon } from "../ui/Icon";
import { useCodeWrap } from "./codeWrap";
import { languageForFence, useHighlight } from "./highlight";

/** Code fences with at least this many lines show their line count and a header collapse toggle. */
const COLLAPSE_MIN_LINES = 25;
/** Lines kept visible with a bottom fade while a long code block is collapsed. */
const COLLAPSE_PREVIEW_LINES = 6;

export const CodeBlock = memo(function CodeBlock({ code, lang, note, actions, picture }: {
  code: string; lang?: string;
  /** Said beside the language. */
  note?: string;
  /** Buttons before the block's own. */
  actions?: ReactNode;
  /** Shown instead of the text, which can still be copied. */
  picture?: ReactNode;
}) {
  const tr = useT();
  const { copied, copy } = useCopyFeedback(2000);
  // A block's own wrap switch lasts while it is on screen; until used, the block follows the setting.
  const setting = useCodeWrap();
  const [ownWrap, setOwnWrap] = useState<boolean>();
  const [collapsed, setCollapsed] = useState(false);
  const reveal = useContext(RevealCallContext);
  // Folded code shows only its beginning, so it opens for a quote that leads into it.
  useEffect(() => { if (reveal?.quote && holdsQuoted(code, reveal.quote.text)) setCollapsed(false); }, [reveal, code]);
  const wrap = ownWrap ?? setting;

  const rawLines = useMemo(() => (code ? code.replace(/\n$/, "").split("\n") : []), [code]);
  const lineCount = rawLines.length;
  const collapsible = !picture && lineCount >= COLLAPSE_MIN_LINES;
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
          {note && <span className="code-lines">{note}</span>}
        </span>
        <span className="code-actions">
          {actions}
          {collapsible && <button type="button" className={`icon-button code-collapse${collapsed ? " on" : ""}`}
            onClick={() => setCollapsed((value) => !value)} aria-expanded={!collapsed}
            aria-label={foldLabel} data-tip={foldLabel}>
            {collapsed
              ? <ArrowsOutLineVertical size={13} aria-hidden="true" />
              : <ArrowsInLineVertical size={13} aria-hidden="true" />}
          </button>}
          {!collapsed && !picture && <button type="button" className={`icon-button code-wrap${wrap ? " on" : ""}`}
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
      {picture ?? <pre className={wrap ? "wrap" : undefined}><code>{shownTokens
        ? shownTokens.map((line, index) => <span key={index} className="code-line">
          {line.map((token, at) => <span key={at} className="cv-tok" style={token.style as CSSProperties}>{token.content}</span>)}
          {index < shownTokens.length - 1 ? "\n" : ""}
        </span>)
        : shownCode}</code></pre>}
      {collapsed && <button type="button" className="code-expand-bar" onClick={() => setCollapsed(false)}>
        <Icon name="chevDown" size={12} />
        {tr("web.code.show_more", { count: hiddenLines })}
      </button>}
    </div>
  );
});
