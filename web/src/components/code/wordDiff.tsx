import type { CSSProperties, ReactNode } from "react";
import type { DiffLine } from "./diff";
import type { Token } from "./highlight";

export type CharRange = { start: number; end: number };

const TOKEN_RE = /[A-Za-z0-9_]+|\s+|[^\sA-Za-z0-9_]+/g;
const MAX_BLOCK_LINES = 24;
const MAX_LINE_CHARS = 600;
const MAX_TOKENS = 160;
const MAX_CHANGE_RATIO = 0.65;
const MIN_SAME_TOKENS = 2;
const MIN_SAME_CHARS = 8;

type SpanToken = { text: string; start: number; end: number };

function tokenize(line: string): SpanToken[] {
  const result: SpanToken[] = [];
  for (const match of line.matchAll(TOKEN_RE)) {
    const start = match.index ?? 0;
    result.push({ text: match[0], start, end: start + match[0].length });
  }
  return result;
}

function mergeRanges(ranges: CharRange[]): CharRange[] {
  if (ranges.length <= 1) return ranges;
  const merged: CharRange[] = [{ ...ranges[0] }];
  for (let i = 1; i < ranges.length; i++) {
    const prev = merged[merged.length - 1];
    if (ranges[i].start <= prev.end) prev.end = Math.max(prev.end, ranges[i].end);
    else merged.push({ ...ranges[i] });
  }
  return merged;
}

/** Token-level LCS diff for a single paired del/add line; returns null if lines are unrelated. */
function diffPair(oldLine: string, newLine: string): { oldMarks: CharRange[]; newMarks: CharRange[] } | null {
  if (!oldLine || !newLine || oldLine === newLine) return null;
  if (oldLine.length > MAX_LINE_CHARS || newLine.length > MAX_LINE_CHARS) return null;
  const a = tokenize(oldLine);
  const b = tokenize(newLine);
  if (a.length > MAX_TOKENS || b.length > MAX_TOKENS) return null;
  const m = a.length;
  const n = b.length;
  const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      dp[i][j] = a[i].text === b[j].text ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const oldChanged: CharRange[] = [];
  const newChanged: CharRange[] = [];
  let i = 0;
  let j = 0;
  let sameChars = 0;
  let sameTokens = 0;
  while (i < m && j < n) {
    if (a[i].text === b[j].text) {
      if (a[i].text.trim()) {
        sameChars += a[i].text.length;
        sameTokens++;
      }
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      oldChanged.push({ start: a[i].start, end: a[i].end });
      i++;
    } else {
      newChanged.push({ start: b[j].start, end: b[j].end });
      j++;
    }
  }
  while (i < m) { oldChanged.push({ start: a[i].start, end: a[i].end }); i++; }
  while (j < n) { newChanged.push({ start: b[j].start, end: b[j].end }); j++; }
  // Require enough shared context so tiny two-word lines and full rewrites stay calm and unfragmented.
  const maxLen = Math.max(oldLine.trim().length, newLine.trim().length);
  if (sameTokens < MIN_SAME_TOKENS || sameChars < MIN_SAME_CHARS) return null;
  if (maxLen > 0 && 1 - sameChars / maxLen > MAX_CHANGE_RATIO) return null;
  return { oldMarks: mergeRanges(oldChanged), newMarks: mergeRanges(newChanged) };
}

/** Pairs adjacent del/add blocks and returns intra-line changed ranges keyed by line index. */
export function computeWordDiff(lines: DiffLine[]): Map<number, CharRange[]> {
  const result = new Map<number, CharRange[]>();
  let idx = 0;
  while (idx < lines.length) {
    if (lines[idx].type !== "del") { idx++; continue; }
    const delStart = idx;
    while (idx < lines.length && lines[idx].type === "del") idx++;
    const delEnd = idx;
    const addStart = idx;
    while (idx < lines.length && lines[idx].type === "add") idx++;
    const addEnd = idx;
    const delCount = delEnd - delStart;
    const addCount = addEnd - addStart;
    const pairs = Math.min(delCount, addCount);
    if (pairs > 0 && Math.max(delCount, addCount) <= MAX_BLOCK_LINES) {
      for (let k = 0; k < pairs; k++) {
        const diff = diffPair(lines[delStart + k].content, lines[addStart + k].content);
        if (!diff) continue;
        if (diff.oldMarks.length) result.set(delStart + k, diff.oldMarks);
        if (diff.newMarks.length) result.set(addStart + k, diff.newMarks);
      }
    }
  }
  return result;
}

/** Renders a diff line with optional syntax tokens and intra-line changed marks. */
export function renderDiffLine(
  content: string,
  tokens: Token[] | undefined,
  marks: CharRange[] | undefined,
  kind: "add" | "del" | "context" | "hunk" | "meta",
): ReactNode {
  if (!marks?.length || (kind !== "add" && kind !== "del")) {
    if (!tokens?.length) return content || " ";
    return tokens.map((token, at) => <span key={at} className="cv-tok" style={token.style as CSSProperties}>
      {token.content}
    </span>);
  }
  const markClass = kind === "add" ? "diff-word-add" : "diff-word-del";
  const segments: Array<{ start: number; end: number; style?: CSSProperties }> = tokens?.length
    ? (() => {
      let pos = 0;
      return tokens.map((token) => {
        const start = pos;
        pos += token.content.length;
        return { start, end: pos, style: token.style as CSSProperties };
      });
    })()
    : [{ start: 0, end: content.length }];
  const nodes: ReactNode[] = [];
  let markIdx = 0;
  for (let s = 0; s < segments.length; s++) {
    const seg = segments[s];
    let cursor = seg.start;
    while (markIdx < marks.length && marks[markIdx].end <= cursor) markIdx++;
    while (cursor < seg.end) {
      const mark = marks[markIdx];
      const inMark = Boolean(mark && mark.start < seg.end && mark.end > cursor);
      if (!inMark) {
        const chunk = content.slice(cursor, seg.end);
        nodes.push(seg.style
          ? <span key={`${s}-${cursor}`} className="cv-tok" style={seg.style}>{chunk}</span>
          : chunk);
        cursor = seg.end;
      } else if (cursor < mark.start) {
        const chunk = content.slice(cursor, mark.start);
        nodes.push(seg.style
          ? <span key={`${s}-${cursor}`} className="cv-tok" style={seg.style}>{chunk}</span>
          : chunk);
        cursor = mark.start;
      } else {
        const end = Math.min(seg.end, mark.end);
        const chunk = content.slice(cursor, end);
        nodes.push(<mark key={`${s}-${cursor}`} className={markClass}>{seg.style
          ? <span className="cv-tok" style={seg.style}>{chunk}</span>
          : chunk}</mark>);
        cursor = end;
        if (cursor >= mark.end) markIdx++;
      }
    }
  }
  return nodes.length ? nodes : " ";
}
