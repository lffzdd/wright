import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { applyAgentTask } from "../../reducerAgents";
import type { ViewState } from "../../types";
import { runActivity } from "./RunStatus";
import { SubagentsBar } from "./SubagentsBar";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const spawn = (id: string) => ({ call_id: id, name: "spawn_agent", phase: "running", arguments: { task: "x" } });
const base = {
  session: { session_id: "session", status: "running", active: true }, history: [], timeline: [], plan: {},
  pending_interactions: [], notices: [], queued_commands: [], agents: [], subagents: [],
  active_turn: { turn_id: "t", prompt: "go", content: "", reasoning: "", tools: [spawn("a"), spawn("b")] },
} as unknown as ViewState;
const report = (state: ViewState, id: string, fields: Record<string, unknown>) => applyAgentTask(state, {
  type: "agent_task", task_id: `task-${id}`, tool_call_id: id, depth: 1, task: "x", status: "running", ...fields,
});

it("sums the turn's subagents as they report, and stops the ones still running", () => {
  const cancel = vi.spyOn(api, "cancelSubagent").mockResolvedValue({ task_id: "", status: "running" });
  const onOpen = vi.fn();
  let state = report(base, "a", { steps: 1, usage: 1000 });
  state = report(state, "a", { steps: 5, usage: 40_000 });
  state = report(state, "b", { steps: 2, usage: 10_000 });
  // Finished in an earlier turn: not part of what is going on now.
  state = report(state, "old", { status: "completed", steps: 9, usage: 90_000 });
  const { container, rerender } = render(<SubagentsBar state={state} onOpen={onOpen} />);
  expect(container.textContent).toBe("2 subagents · 2 running7 steps50k tokensStop all");
  fireEvent.click(screen.getByRole("button", { name: /2 subagents/ }));
  expect(onOpen).toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Stop all" }));
  expect(cancel.mock.calls.map((call) => call[1])).toEqual(["task-a", "task-b"]);

  state = report(state, "a", { status: "completed", steps: 6, usage: 41_000 });
  rerender(<SubagentsBar state={state} onOpen={onOpen} />);
  expect(container.textContent).toContain("2 subagents · 1 running · 1 done");
  state = report(state, "b", { status: "completed", steps: 3, usage: 12_000 });
  rerender(<SubagentsBar state={state} onOpen={onOpen} />);
  expect(container.innerHTML).toBe("");
});

it("keeps showing one that runs on in the background after its turn", () => {
  const state = { ...report(base, "a", { steps: 1 }), active_turn: null };
  render(<SubagentsBar state={state} onOpen={vi.fn()} />);
  expect(screen.getByRole("button", { name: "1 subagent · 1 running" })).toBeTruthy();
});

it("says the turn waits for subagents instead of naming the tool", () => {
  expect(runActivity(base)).toEqual({ key: "web.run.delegating" });
});
