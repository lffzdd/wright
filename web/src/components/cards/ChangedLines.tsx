import { useMemo } from "react";
import { parseDiff } from "../code/diff";
import { computeWordDiff, renderDiffLine } from "../code/wordDiff";

/** Lines of instructions that come and go. */
export function ChangedLines({ patch }: { patch: string }) {
  // The dash of a list next to the sign would read as another sign.
  const lines = useMemo(() => parseDiff(patch).lines
    .map((line) => ({ ...line, content: line.content.replace(/^(\s*)- /, "$1• ") })), [patch]);
  const marks = useMemo(() => computeWordDiff(lines), [lines]);
  return <div className="rule-lines">
    {lines.map((line, index) => <p key={index} className={line.type}>
      <span aria-hidden="true">{line.type === "add" ? "+" : "−"}</span>
      <span>{renderDiffLine(line.content, undefined, marks.get(index), line.type)}</span></p>)}
  </div>;
}
