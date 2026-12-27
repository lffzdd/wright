import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { parseDiff } from "./diff";
import { computeWordDiff, renderDiffLine } from "./wordDiff";

describe("intra-line word diff", () => {
  it("highlights changed tokens inside paired del/add lines", () => {
    const patch = [
      "@@ -1,2 +1,2 @@",
      "-const timeout = fetchData(url, 1500, false);",
      "+const timeout = fetchData(url, 3000, true);",
    ].join("\n");
    const { lines } = parseDiff(patch);
    const marks = computeWordDiff(lines);
    expect(marks.has(1)).toBe(true);
    expect(marks.has(2)).toBe(true);
    const { container: delBox } = render(<span>{renderDiffLine(lines[1].content, undefined, marks.get(1), "del")}</span>);
    const { container: addBox } = render(<span>{renderDiffLine(lines[2].content, undefined, marks.get(2), "add")}</span>);
    expect([...delBox.querySelectorAll("mark.diff-word-del")].map((el) => el.textContent)).toEqual(["1500", "false"]);
    expect([...addBox.querySelectorAll("mark.diff-word-add")].map((el) => el.textContent)).toEqual(["3000", "true"]);
  });

  it("skips tiny two-word lines and unrelated full rewrites", () => {
    const patch = [
      "@@ -1,3 +1,3 @@",
      "-old line",
      "+new line",
      "-alpha beta gamma delta",
      "+completely unrelated replacement words",
    ].join("\n");
    const { lines } = parseDiff(patch);
    const marks = computeWordDiff(lines);
    expect(marks.size).toBe(0);
  });

  it("preserves syntax tokens while wrapping changed slices", () => {
    const content = "const n = 10;";
    const tokens = [
      { content: "const ", style: { "--shiki-dark": "#c678dd" } },
      { content: "n = ", style: { "--shiki-dark": "#abb2bf" } },
      { content: "10", style: { "--shiki-dark": "#d19a66" } },
      { content: ";", style: { "--shiki-dark": "#abb2bf" } },
    ];
    const { container } = render(
      <span>{renderDiffLine(content, tokens, [{ start: 10, end: 12 }], "add")}</span>,
    );
    expect(container.textContent).toBe(content);
    const mark = container.querySelector("mark.diff-word-add");
    expect(mark?.textContent).toBe("10");
    expect(mark?.querySelector(".cv-tok")).toBeTruthy();
  });
});
