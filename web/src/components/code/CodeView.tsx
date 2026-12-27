import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { useCodeWrap } from "./codeWrap";
import { useHighlight } from "./highlight";

export type CodeLine = {
  /** Line number shown in the gutter. */
  num?: number;
  text: string;
  /** Replaces the syntax-colored text, e.g. with search marks. */
  content?: ReactNode;
};

export type LineRange = { from: number; to: number };

/** The nearest box around the lines that scrolls them. */
function scrollBox(row: HTMLElement): HTMLElement | null {
  for (let box = row.parentElement; box; box = box.parentElement) {
    if (box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY)) return box;
  }
  return null;
}

/**
 * Source lines with a line-number gutter and syntax colors.
 *
 * `card` caps its height for the timeline; `panel` grows with its container.
 * Long lines follow the "Wrap code lines" setting unless `wrap` says otherwise; when they
 * wrap, the gutter stays put and only a line's first row is numbered.
 */
export function CodeView({ lines, lang, variant = "card", wrap, focusLine, marked, onLine, onNumber, label }: {
  lines: CodeLine[];
  lang?: string;
  variant?: "card" | "panel";
  wrap?: boolean;
  focusLine?: number;
  /** Lines picked by their numbers. */
  marked?: LineRange;
  /** A press on a line's number; `extend` with Shift held. */
  onNumber?: (num: number, extend: boolean) => void;
  onLine?: (num: number) => void;
  label?: string;
}) {
  const setting = useCodeWrap();
  const wrapped = wrap ?? setting;
  const code = lines.map((line) => line.text).join("\n");
  const tokens = useHighlight(code, lang);
  const focused = useRef<HTMLDivElement>(null);
  // Scroll only the box around the lines; scrollIntoView would also move the page around it.
  useEffect(() => {
    const row = focused.current, container = row && scrollBox(row);
    if (!row || !container) return;
    const center = () => {
      const above = row.getBoundingClientRect().top - container.getBoundingClientRect().top;
      container.scrollTop += above - (container.clientHeight - row.offsetHeight) / 2;
    };
    center();
    if (typeof ResizeObserver === "undefined") return;
    // A panel that just opened is still finding its size. The reader's own scrolling ends this.
    const observer = new ResizeObserver(center);
    observer.observe(container);
    const stop = () => observer.disconnect();
    const moves = ["wheel", "pointerdown", "keydown", "touchstart"] as const;
    moves.forEach((name) => container.addEventListener(name, stop, { passive: true }));
    return () => {
      stop();
      moves.forEach((name) => container.removeEventListener(name, stop));
    };
  }, [focusLine]);
  const gutter = lines.some((line) => line.num !== undefined);
  const digits = Math.max(2, ...lines.map((line) => String(line.num ?? "").length));
  return <div className={`cv cv-${variant}${wrapped ? " cv-wrap" : ""}`} style={{ "--cv-digits": digits } as CSSProperties} role="region" aria-label={label} tabIndex={0}>
    <div className="cv-body">
      {lines.map((line, index) => {
        const focus = focusLine !== undefined && line.num === focusLine;
        const picked = marked && line.num !== undefined && line.num >= marked.from && line.num <= marked.to;
        const clickable = onLine && line.num !== undefined;
        return <div key={index} ref={focus ? focused : undefined} className={`cv-row${focus ? " cv-focus" : ""}${picked ? " cv-marked" : ""}${clickable ? " cv-link" : ""}`}
          onClick={clickable ? () => onLine(line.num!) : undefined}>
          {gutter && <span className={`cv-num${onNumber ? " cv-pick" : ""}`} aria-hidden="true"
            onMouseDown={onNumber && line.num !== undefined ? (event) => {
              // Shift would otherwise select the text in between.
              event.preventDefault();
              onNumber(line.num!, event.shiftKey);
            } : undefined}>{line.num ?? ""}</span>}
          <span className="cv-src">{line.content ?? (tokens?.[index]?.length
            ? tokens[index].map((token, at) => <span key={at} className="cv-tok" style={token.style as CSSProperties}>{token.content}</span>)
            : line.text || " ")}</span>
        </div>;
      })}
    </div>
  </div>;
}
