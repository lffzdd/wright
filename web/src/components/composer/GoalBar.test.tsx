import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocale } from "../../i18n";
import type { SessionGoal } from "../../types";
import { GoalBar } from "./GoalBar";

beforeEach(() => setLocale("en"));
afterEach(cleanup);

const goalOf = (more: Partial<SessionGoal> = {}): SessionGoal => ({
  id: "g", objective: "All tests pass", status: "active", code: "", reason: "", judging: false, resume_at: null,
  max_turns: null, max_tokens: null, turns: 2, tokens: 1500, seconds: 61, ...more,
});

function show(more: Partial<SessionGoal> = {}, readOnly = false) {
  const onChange = vi.fn().mockResolvedValue(undefined);
  render(<GoalBar goal={goalOf(more)} readOnly={readOnly} onChange={onChange} onError={() => undefined} />);
  return onChange;
}
const button = (name: string) => screen.queryByRole("button", { name });

it("can be paused while it goes on, and shows the last check on a click", async () => {
  const onChange = show({ reason: "One test fails.", max_turns: 20 });
  expect(screen.getByText("Working toward the goal")).toBeTruthy();
  expect(button("Go on with the goal")).toBeNull();
  fireEvent.click(button("Pause goal")!);
  expect(onChange).toHaveBeenCalledWith("pause");
  await waitFor(() => expect(button("Pause goal")!.hasAttribute("disabled")).toBe(false));
  fireEvent.click(screen.getByTitle("Show the whole goal"));
  expect(screen.getByText("One test fails.")).toBeTruthy();
  expect(screen.getByText("2 of 20 turns · 1m 01s · 1.5K tokens")).toBeTruthy();
});

it("goes on after a pause, and only offers to be cleared once it is reached", () => {
  const onChange = show({ status: "blocked", code: "blocked", reason: "A key is needed." });
  expect(screen.getByText("A key is needed.")).toBeTruthy();
  expect(screen.getByText("Needs you")).toBeTruthy();
  fireEvent.click(button("Go on with the goal")!);
  expect(onChange).toHaveBeenCalledWith("resume");
});

it("offers nothing but to be cleared once it is reached", () => {
  show({ status: "done", code: "met" });
  expect(screen.getByText("Goal reached")).toBeTruthy();
  expect([button("Pause goal"), button("Go on with the goal")]).toEqual([null, null]);
  expect(button("Clear goal")).toBeTruthy();
});

it("says when it goes on by itself, and can only be read in a session that cannot run", () => {
  show({ status: "waiting", code: "usage_limit", resume_at: Date.now() / 1000 }, true);
  expect(screen.getByText(/Usage limit reached, goes on at \d/)).toBeTruthy();
  expect(button("Go on with the goal")).toBeNull();
  expect(button("Clear goal")).toBeNull();
});
