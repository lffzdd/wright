import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ViewState } from "../../types";
import { PlanReady } from "./PlanReady";

afterEach(cleanup);

const view = (session: Record<string, unknown>, statuses: string[]) => ({
  session: { session_id: "s", interaction_mode: "plan", permission_mode: "default", ...session }, queued_commands: [],
  plan: { steps: statuses.map((status, index) => ({ id: `step_${index}`, title: "x", status, note: "" })) },
}) as unknown as ViewState;

function show(state: ViewState, busy = false, onStart = vi.fn(() => Promise.resolve()), onError = vi.fn()) {
  render(<PlanReady state={state} busy={busy} onStart={onStart} onError={onError} />);
  return { onStart, onError };
}

it("starts the plan as it is, or without asking about edits", () => {
  const { onStart } = show(view({}, ["completed", "pending", "blocked"]));
  expect(screen.getByText("Plan ready · 2 steps to do")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Start, accept edits" }));
  expect(onStart).toHaveBeenLastCalledWith("acceptEdits");
});

it("offers one way when edits are not asked about anyway", () => {
  const { onStart } = show(view({ permission_mode: "auto" }, ["pending"]));
  expect(screen.getAllByRole("button")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Start" }));
  expect(onStart).toHaveBeenCalledWith(undefined);
});

it("lets a failed start be tried again", async () => {
  const { onError } = show(view({}, ["pending"]), false, vi.fn(() => Promise.reject(new Error("no"))));
  const start = screen.getByRole("button", { name: "Start" }) as HTMLButtonElement;
  fireEvent.click(start);
  expect(start.disabled).toBe(true);
  await waitFor(() => expect(start.disabled).toBe(false));
  expect(onError).toHaveBeenCalled();
});

it("stays away without an open plan, in other modes and while something runs", () => {
  show(view({}, ["completed", "skipped"]));
  show(view({ interaction_mode: "agent" }, ["pending"]));
  show(view({ interaction_mode: "ask", permission_mode: "plan" }, ["pending"]));
  show(view({}, ["pending"]), true);
  expect(screen.queryAllByRole("button")).toHaveLength(0);
});
