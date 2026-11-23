import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { highlightMentionPath } from "./mentionMenu";

describe("highlightMentionPath", () => {
  it("wraps the matched segment in a bold element", () => {
    const { container } = render(<span>{highlightMentionPath("src/example.ts", "exam")}</span>);
    expect(screen.getByText("exam").tagName).toBe("B");
    expect(container.textContent).toBe("src/example.ts");
  });
});