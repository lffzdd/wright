import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ViewState } from "../../types";
import { StatusCard } from "./StatusCard";

const view = (changes: Record<string, unknown>) => ({
  session: { session_id: "s", permission_mode: "acceptEdits", execution_mode: "sandbox" },
  usage: { context_tokens: 30_000, context_limit: 120_000 }, pending_interactions: [], ...changes,
}) as unknown as ViewState;
afterEach(cleanup);

it("says how full the context is and what the session may do, and opens either", () => {
  const onTab = vi.fn();
  render(<StatusCard state={view({})} onTab={onTab} />);
  fireEvent.click(screen.getByRole("button", { name: /^Context\s*25% used$/ }));
  fireEvent.click(screen.getByRole("button", { name: /^Permissions.* · Sandbox$/ }));
  expect(onTab.mock.calls).toEqual([["context"], ["permissions"]]);
});

it("shows a trace of context as less than one percent, and an unknown one as unknown", () => {
  const { rerender } = render(<StatusCard onTab={vi.fn()}
    state={view({ context_breakdown: { total: 90_000, used: 200, limit: 128_000, categories: [] } })} />);
  expect(screen.getByText("<1% used")).toBeTruthy();
  rerender(<StatusCard state={view({ usage: {} })} onTab={vi.fn()} />);
  expect(screen.getByText("—")).toBeTruthy();
});

it("puts permission requests that wait before the mode; questions do not count", () => {
  render(<StatusCard onTab={vi.fn()}
    state={view({ pending_interactions: [{ kind: "permission" }, { kind: "question" }] })} />);
  expect(screen.getByRole("button", { name: /^Permissions\s*1 waiting$/ }).className).toContain("alert");
});
