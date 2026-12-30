import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ContextBreakdown } from "../../types";
import { carriedBy } from "./carried";
import { ContextRing } from "./ContextRing";

afterEach(cleanup);

describe("ContextRing", () => {
  it("shows the share as a ring and keeps the exact figures in its label", () => {
    render(<ContextRing breakdown={{ total: 24_400, limit: 128_000 }} />);
    const ring = screen.getByRole("meter");
    expect(ring.getAttribute("aria-valuenow")).toBe("19");
    expect(ring.getAttribute("aria-label")).toContain("24.4k / 128k");
    expect(screen.queryByText("19%")).toBeNull();
    expect(screen.getByRole("tooltip").textContent).toBe("Context 24.4k / 128k tokens");
    expect((ring.querySelector(".ring-fg") as SVGCircleElement).style.strokeDashoffset).toBe(String(94.25 * (1 - 0.19)));
  });

  it("shows the percentage once the context is filling up", () => {
    render(<ContextRing breakdown={{ total: 75, limit: 100 }} />);
    expect(screen.getByText("75%")).toBeTruthy();
  });

  it("puts the restored usage line on the clickable control", () => {
    render(<ContextRing breakdown={{ total: 24_400, limit: 128_000 }} onDetails={() => undefined} />);
    expect(screen.getByRole("button").getAttribute("aria-label")).toBe("Context 24.4k / 128k tokens");
    expect(screen.getByRole("tooltip").textContent).toBe("Context 24.4k / 128k tokens");
    expect(screen.getByRole("meter").getAttribute("aria-valuenow")).toBe("19");
  });

  it("escalates its tone as the context fills", () => {
    const { rerender } = render(<ContextRing breakdown={{ total: 10, limit: 100 }} />);
    expect(document.querySelector(".ctx-ring")?.className).not.toMatch(/warn|full/);
    rerender(<ContextRing breakdown={{ total: 75, limit: 100 }} />);
    expect(document.querySelector(".ctx-ring")?.className).toMatch(/warn/);
    rerender(<ContextRing breakdown={{ total: 95, limit: 100 }} />);
    expect(document.querySelector(".ctx-ring")?.className).toMatch(/full/);
  });
});

describe("what a request took along", () => {
  const breakdown: ContextBreakdown = {
    total: 9_000, used: 8_000, limit: 80_000, folded: { count: 2, tokens: 3_000 },
    categories: [
      { id: "system_prompt", tokens: 1_500, share: 0, count: 1, items: [
        { label: "Rules", key: "system_rules", tokens: 900 },
        { label: "Project instructions", key: "system_project", tokens: 600 },
      ] },
      { id: "tool_schemas", tokens: 4_000, share: 0, count: 20, items: [] },
      { id: "user", tokens: 50, share: 0, count: 1, items: [{ label: "How do we deploy?", tokens: 50 }] },
      { id: "assistant", tokens: 150, share: 0, count: 1, items: [] },
      { id: "recalled_memory", tokens: 380, share: 0, count: 1, items: [
        { label: "Recalled facts", key: "recalled_facts", tokens: 300, count: 4, names: ["Deploys go out on Friday", "b", "c", "d"] },
        { label: "Reply defaults", key: "reply_defaults", tokens: 80, count: 1, names: ["Reply briefly"] },
      ] },
      { id: "output_reserve", tokens: 1_000, share: 0, count: 0, items: [] },
    ],
  };

  it("counts every token once, and not the room for the reply", () => {
    const kinds = carriedBy(breakdown);
    expect(kinds.map(({ id, tokens }) => [id, tokens])).toEqual([
      ["tools", 4_000], ["basics", 900], ["project", 600], ["recalled", 300], ["talk", 200], ["rules", 80],
    ]);
  });

  it("says why, names what was remembered, and leads to the details", () => {
    const onDetails = vi.fn();
    render(<ContextRing breakdown={breakdown} onDetails={onDetails} />);
    fireEvent.click(screen.getByRole("button"));
    const card = screen.getByRole("menu");
    expect(card.textContent).toContain("Taken along: about 8.0k, 10%");
    expect(card.textContent).toContain("Bears on what you just wrote\n· Deploys go out on Friday\n· b\n· c\n· 1 more");
    expect(card.textContent).toContain("You said they always apply\n· Reply briefly");
    expect(card.textContent).toContain("2 old results left out");
    // Only the way to the details can be clicked.
    fireEvent.click(screen.getByRole("menuitem"));
    expect(onDetails).toHaveBeenCalledOnce();
    expect(screen.queryByRole("menu")).toBeNull();
  });
});
