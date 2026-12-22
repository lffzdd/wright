import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { TimelineItem, ViewState } from "../../types";
import { OpenFileContext } from "../code/openFile";
import { SubagentPanel } from "./SubagentDetail";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const saved = { task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed",
  task: "Read the routes", steps_used: 3, step_budget: 20, total_tokens: 12000, cost_usd: 0.0123, error: "",
  result: "Routes are fine." };
const view = (active: boolean, subagents: NonNullable<ViewState["subagents"]>) => ({
  session: { session_id: "session", status: "idle", active, project_id: "proj" }, subagents,
  history: [], timeline: [], active_turn: null, plan: {}, pending_interactions: [], notices: [], queued_commands: [],
}) as unknown as ViewState;
const items: TimelineItem[] = [
  { id: "c:user", kind: "text", role: "user", text: "Read the routes" },
  { id: "read", call_id: "read", kind: "tool", name: "read", phase: "succeeded", arguments: { file: "routes.py" },
    result: { ok: true, data: { content: "1\troute" } } },
  { id: "c:mid", kind: "text", role: "assistant", text: "Checking the routes file." },
  { id: "child", call_id: "child-spawn", kind: "tool", name: "spawn_agent", phase: "succeeded", arguments: { task: "y" } },
  { id: "c:end", kind: "text", role: "assistant", text: "Routes are fine." },
];
const panel = (state: ViewState, onOpen = vi.fn(), taskId = "task-1") => (
  <SubagentPanel state={state} taskId={taskId} onOpen={onOpen}><p>overview</p></SubagentPanel>
);

describe("a subagent's details", () => {
  it("goes from the task through the folded steps to the answer, shown once", async () => {
    const load = vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: ["r"] });
    const { container } = render(panel(view(false, [saved])));
    expect([...container.querySelectorAll(".subagent-block > button")]
      .map((node) => node.getAttribute("aria-expanded"))).toEqual(["false", "false", "false"]);
    fireEvent.click(screen.getByText("Steps · 3"));
    await waitFor(() => expect(container.querySelector('[data-call-id="read"]')).toBeTruthy());
    expect(load).toHaveBeenCalledWith("session", "task-1", "proj");
    expect([...container.querySelectorAll(".subagent-section-label")].map((node) => node.textContent))
      .toEqual(["Task", "Steps · 3", "More"]);
    expect(container.textContent?.match(/Routes are fine\./g)).toHaveLength(1);
    expect(container.querySelector(".subagent-step-text")?.textContent).toContain("Checking the routes file.");
    expect(container.querySelector(".subagent-meta")?.textContent).toBe("3 steps · $0.0123");
    // Requests are read from a running session only.
    expect(screen.queryByRole("button", { name: /Model requests/ })).toBeNull();
  });

  it("shows the steps at once while there is no answer, and folds them when it comes", () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const { container, rerender } = render(panel(view(true, [{ ...saved, status: "running", result: "" }])));
    const steps = () => container.querySelector('.subagent-block-scroll[aria-label="Steps"]') !== null;
    expect(steps()).toBe(true);
    rerender(panel(view(true, [saved])));
    expect(steps()).toBe(false);
  });

  it("opens a file the answer names, as the conversation does", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const resolve = vi.spyOn(api, "resolveFiles").mockResolvedValue({ resolved: { "src/routes.py": "src/routes.py" } });
    const openFile = vi.fn();
    render(<OpenFileContext.Provider value={openFile}>
      {panel(view(true, [{ ...saved, result: "See `src/routes.py`." }]))}
    </OpenFileContext.Provider>);
    const file = screen.getByText("src/routes.py");
    await waitFor(() => expect(file.getAttribute("data-file-resolvable")).toBe("true"));
    fireEvent.click(file);
    expect(openFile.mock.calls[0][0]).toBe("src/routes.py");
    expect(resolve).toHaveBeenCalledTimes(1);
  });

  it("links to a subagent it started", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const onOpen = vi.fn();
    const child = { ...saved, task_id: "task-2", parent_id: "task-1", tool_call_id: "child-spawn", task: "Dig deeper" };
    render(panel(view(false, [saved, child]), onOpen));
    fireEvent.click(screen.getByText("Steps · 3"));
    fireEvent.click(await screen.findByRole("button", { name: "Dig deeper" }));
    expect(onOpen).toHaveBeenCalledWith("task-2");
  });

  it("opens its model requests in an open session", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: ["req-1", "req-2"] });
    const recorded = vi.spyOn(api, "recordedRequest").mockRejectedValue(new Error("not needed here"));
    render(panel(view(true, [saved])));
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(await screen.findByRole("button", { name: "Model requests (2)" }));
    await waitFor(() => expect(recorded).toHaveBeenCalledWith("session", "req-2"));
  });

  it("falls back to the overview when the subagent is gone", () => {
    render(panel(view(false, []), vi.fn(), "gone"));
    expect(screen.getByText("overview")).toBeTruthy();
  });
});
