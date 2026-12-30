// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RuntimeSetting } from "../../../types";
import { ContextLength, contextStops, parseTokens } from "./TokenAmount";

afterEach(cleanup);

const item = (value: number) => ({
  key: "llm.context_limit", kind: "int", default: 0, value, choices: [], scopes: ["user"],
}) as unknown as RuntimeSetting;

it("reads amounts the way people write them", () => {
  expect([parseTokens("300k"), parseTokens("1.5M"), parseTokens(" 300,000 "), parseTokens("a lot")])
    .toEqual([300_000, 1_500_000, 300_000, "a lot"]);
});

it("ends at the window of the model", () => {
  expect(contextStops(272_000).slice(-2)).toEqual([270_000, 272_000]);
  expect(contextStops(1_000_000).slice(-2)).toEqual([950_000, 1_000_000]);
  expect(contextStops(16_000)).toEqual([16_000]);
});

it("says what automatic comes to for the model, stores a pick, and goes back", () => {
  const apply = vi.fn();
  const { rerender } = render(<ContextLength item={item(0)} window={1_000_000} label="Context" stored={0}
    disabled={false} apply={apply} actions={[]} />);
  const slider = screen.getByRole("slider", { name: "Context" });
  expect(slider.getAttribute("aria-valuetext")).toBe("Automatic (400K)");
  expect(screen.queryByRole("button")).toBeNull();
  fireEvent.change(slider, { target: { value: slider.getAttribute("max") } });
  fireEvent.pointerUp(slider);
  expect(apply).toHaveBeenLastCalledWith(1_000_000);

  // A smaller model: no more than it has, whatever was picked for the one before.
  rerender(<ContextLength item={item(1_000_000)} window={272_000} label="Context" stored={1_000_000}
    disabled={false} apply={apply} actions={[]} />);
  expect(slider.getAttribute("aria-valuetext")).toBe("272K");
  fireEvent.click(screen.getByRole("button", { name: "Automatic" }));
  expect(apply).toHaveBeenLastCalledWith(null);
});
