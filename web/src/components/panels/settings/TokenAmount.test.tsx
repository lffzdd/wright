// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RuntimeSetting } from "../../../types";
import { ContextAmount, parseTokens } from "./TokenAmount";

afterEach(cleanup);

const item = (value: number) => ({
  key: "llm.context_limit", kind: "int", default: 0, value, choices: [], scopes: ["user"],
}) as unknown as RuntimeSetting;

it("reads amounts the way people write them", () => {
  expect([parseTokens("300k"), parseTokens("1.5M"), parseTokens(" 300,000 "), parseTokens("a lot")])
    .toEqual([300_000, 1_500_000, 300_000, "a lot"]);
});

it("says what automatic comes to for the model, and stores a pick", () => {
  const apply = vi.fn();
  const { rerender } = render(<ContextAmount item={item(0)} window={1_000_000} label="Context" stored={0}
    disabled={false} apply={apply} actions={[]} />);
  const button = screen.getByRole("button", { name: "Context" });
  expect(button.textContent).toContain("Automatic (400K)");
  fireEvent.click(button);
  fireEvent.click(screen.getByRole("menuitemradio", { name: "1M tokens" }));
  expect(apply).toHaveBeenLastCalledWith(1_000_000);

  rerender(<ContextAmount item={item(300_000)} window={272_000} label="Context" stored={300_000}
    disabled={false} apply={apply} actions={[]} />);
  expect(button.textContent).toContain("300K tokens");
  fireEvent.click(button);
  fireEvent.click(screen.getByRole("menuitemradio", { name: "Automatic (272K)" }));
  expect(apply).toHaveBeenLastCalledWith(null);
});
