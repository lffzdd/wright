import type { TimelineItem, ToolState, ViewState } from "../../types";
import { parseDiff, type DiffLine } from "../code/diff";

export type Severity = "high" | "medium" | "low";
export type Finding = {
  id: string;
  path: string;
  /** Null when it is about the whole file. */
  line: number | null;
  /** The text of that line when it was reported, to find it again. */
  code: string;
  severity: Severity;
  title: string;
  body: string;
};
export type Review = { callId: string; findings: Finding[] };

/** The findings a review handed in, or null for the result of any other call. */
export function findingsOf(display: unknown): Finding[] | null {
  const found = display && typeof display === "object" ? (display as { findings?: unknown }).findings : null;
  return Array.isArray(found) ? found as Finding[] : null;
}

const fromItem = (item: TimelineItem): Review | null => {
  const findings = item.kind === "tool" ? findingsOf(item.result?.display) : null;
  return findings && { callId: item.call_id || item.id, findings };
};
const fromTool = (tool: ToolState): Review | null => {
  const findings = findingsOf(tool.display);
  return findings && { callId: tool.call_id, findings };
};

/** The last review of a conversation; a later one replaces it. */
export function latestReview(state: Pick<ViewState, "timeline" | "active_turn">): Review | null {
  for (const tool of [...(state.active_turn?.tools ?? [])].reverse()) {
    const review = fromTool(tool);
    if (review) return review;
  }
  for (let index = (state.timeline?.length ?? 0) - 1; index >= 0; index -= 1) {
    const review = fromItem(state.timeline![index]);
    if (review) return review;
  }
  return null;
}

export type Placed = {
  /** Findings by the index of the diff line they go under. */
  at: Map<number, Finding[]>;
  /** Those whose line is not in the diff. */
  above: Finding[];
  /** Ids of those whose line has another text now. */
  changed: Set<string>;
};

/** Where findings go in the diff of their file. Lines move when code is edited, so their text decides. */
export function placeFindings(findings: Finding[], patch: string): Placed {
  const placed: Placed = { at: new Map(), above: [], changed: new Set() };
  const { lines } = parseDiff(patch);
  for (const finding of findings) {
    const index = finding.line === null ? -1 : closestLine(lines, finding.line, finding.code);
    if (index >= 0) placed.at.set(index, [...(placed.at.get(index) ?? []), finding]);
    else {
      placed.above.push(finding);
      if (finding.line !== null && lines.some((line) => line.newNum === finding.line)) placed.changed.add(finding.id);
    }
  }
  return placed;
}

function closestLine(lines: DiffLine[], wanted: number, code: string): number {
  let best = -1;
  let distance = Infinity;
  lines.forEach((line, index) => {
    // The reported text is cut when the line is very long.
    if (line.newNum === null || !code || line.content.trim().slice(0, code.length) !== code) return;
    if (line.content.trim().length > code.length && code.length < 400) return;
    const away = Math.abs(line.newNum - wanted);
    if (away < distance) { best = index; distance = away; }
  });
  return best;
}

export const placeOf = (finding: Finding) => finding.line === null ? finding.path : `${finding.path}:${finding.line}`;

/** What the agent is asked to fix; it stands on its own, so it also works in a new conversation. */
export function fixRequest(findings: Finding[], intro: string): string {
  return [intro, ...findings.map((finding, index) => {
    const quoted = finding.code ? `\n> ${finding.code}` : "";
    return `${findings.length > 1 ? `${index + 1}. ` : ""}${placeOf(finding)}${quoted}\n${finding.title}\n${finding.body}`;
  })].join("\n\n");
}
