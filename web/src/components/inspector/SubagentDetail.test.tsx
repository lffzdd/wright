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
      .map((node) => node.getAttribute("aria-expanded"))).toEqual(["false"]);
    expect(container.querySelector(".subagent-asked")?.textContent).toBe("Main agentRead the routes");
    fireEvent.click(await screen.findByText("Steps · 3"));
    await waitFor(() => expect(container.querySelector('[data-call-id="read"]')).toBeTruthy());
    expect(load).toHaveBeenCalledWith("session", "task-1", "proj");
    expect([...container.querySelectorAll(".subagent-section-label")].map((node) => node.textContent))
      .toEqual(["Steps · 3", "More"]);
    expect(container.textContent?.match(/Routes are fine\./g)).toHaveLength(1);
    expect(container.querySelector(".subagent-step-text")?.textContent).toContain("Checking the routes file.");
    expect(container.querySelector(".subagent-meta")?.textContent).toBe("3 steps · $0.0123");
    // Requests are read from a running session only.
    expect(screen.queryByRole("button", { name: /Model requests/ })).toBeNull();
  });

  it("shows the steps at once while there is no answer, and folds them when it comes", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const { container, rerender } = render(panel(view(true, [{ ...saved, status: "running", result: "" }])));
    const steps = () => container.querySelector('.subagent-block-scroll[aria-label="Steps"]') !== null;
    expect(screen.getByText("Working…")).toBeTruthy();
    await waitFor(() => expect(steps()).toBe(true));
    rerender(panel(view(true, [saved])));
    expect(steps()).toBe(false);
  });

  it("opens a file the answer names, as the conversation does", async () => {
    const said = [...items.slice(0, -1), { ...items.at(-1)!, text: "See `src/routes.py`." }];
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items: said, requests: [] });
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

  it("reads as the conversation that was held with it, under the name of its preset", async () => {
    const say = (id: string, role: string, text: string) => ({ id, kind: "text", role, text }) as TimelineItem;
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", requests: [], items: [
      say("1", "user", "Meals for today"), say("2", "assistant", "Oats."),
      say("3", "user", "And tomorrow"), say("4", "assistant", "Toast."),
    ] });
    const call = (id: string, args: object) => ({ id, call_id: id, kind: "tool", name: "spawn_agent", arguments: args });
    const meals = { ...saved, agent: "Meals", title: "Tomorrow", task: "Meals for today", rounds: 2, result: "Toast." };
    const state = { ...view(true, [meals]), timeline: [call("call-spawn", { agent_task_id: "new", title: "Today", task: "Meals for today" }),
        call("call-2", { agent_task_id: "task-1", title: "Tomorrow", task: "And tomorrow" })] } as unknown as ViewState;
    const { container } = render(panel(state));
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Meals");
    await waitFor(() => expect([...container.querySelectorAll(".subagent-round")].map((node) => node.textContent))
      .toEqual(["Main agentMeals for todayOats.", "Main agentAnd tomorrowToast."]));
    expect(screen.queryByText(/Steps/)).toBeNull();
  });

  it("links to a subagent it started", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const onOpen = vi.fn();
    const child = { ...saved, task_id: "task-2", parent_id: "task-1", tool_call_id: "child-spawn", task: "Dig deeper" };
    render(panel(view(false, [saved, child]), onOpen));
    fireEvent.click(await screen.findByText("Steps · 3"));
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

describe("telling a subagent more", () => {
  const told = { id: "c:told", kind: "text", role: "user", text: "And the tests?" } as TimelineItem;

  it("sends what was typed and shows it as the person's until its record has it", async () => {
    const load = vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const send = vi.spyOn(api, "messageSubagent").mockResolvedValue({ task_id: "task-1", status: "running" });
    const { container, rerender } = render(panel(view(true, [saved])));
    const box = screen.getByRole("textbox", { name: "Tell this subagent more" });
    fireEvent.change(box, { target: { value: "  And the tests? " } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(send).toHaveBeenCalledWith("session", "task-1", "And the tests?"));
    await waitFor(() => expect((box as HTMLTextAreaElement).value).toBe(""));

    load.mockResolvedValue({ task_id: "task-1", items: [...items, told], requests: [] });
    rerender(panel(view(true, [{ ...saved, status: "running", rounds: 2 }])));
    const asked = () => [...container.querySelectorAll(".subagent-asked")].map((node) => node.textContent);
    await waitFor(() => expect(asked()).toEqual(["Main agentRead the routes", "YouAnd the tests?"]));
    // The answer of the round before stays under what it answers.
    await waitFor(() => expect(container.querySelector(".subagent-round")?.textContent).toContain("Routes are fine."));
    expect(asked()).toHaveLength(2);
  });

  it("keeps the text and says why when it could not be sent", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    vi.spyOn(api, "messageSubagent").mockRejectedValue(new Error("It is no longer kept"));
    render(panel(view(true, [saved])));
    const box = screen.getByRole("textbox") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "more" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect((await screen.findByRole("alert")).textContent).toBe("It is no longer kept");
    expect(box.value).toBe("more");
  });

  it("is only for the session's own subagents, while the session is open", () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const { rerender } = render(panel(view(false, [saved])));
    expect(screen.queryByRole("textbox")).toBeNull();
    rerender(panel(view(true, [saved, { ...saved, task_id: "task-2", parent_id: "task-1" }]), vi.fn(), "task-2"));
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("what a subagent changed in its own directory", () => {
  const apart = { ...saved, worktree: "/w/one", changed_files: ["a.py", "b.py"] };

  it("is merged on a click", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    const merge = vi.spyOn(api, "mergeSubagent")
      .mockResolvedValue({ task_id: "task-1", applied: true, merged_files: ["a.py", "b.py"], conflicts: [] });
    const { rerender } = render(panel(view(true, [apart])));
    expect(screen.getByRole("heading", { name: "2 changed files, not in the project yet" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(merge).toHaveBeenCalledWith("session", "task-1"));
    rerender(panel(view(true, [saved])));
    expect(screen.queryByText(/not in the project yet/)).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("Merged into the project: 2 files.");
  });

  it("names the files in conflict and hands the merge to the agent", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    vi.spyOn(api, "mergeSubagent").mockResolvedValue({ task_id: "task-1", applied: false, merged_files: [],
      conflicts: [{ file: "b.py", kind: "both_changed", marked: false }] });
    const onAsk = vi.fn();
    const { container } = render(<SubagentPanel state={view(true, [apart])} taskId="task-1" onOpen={vi.fn()} onAsk={onAsk}>
      <p>overview</p></SubagentPanel>);
    fireEvent.click(screen.getByRole("button", { name: "Merge" }));
    fireEvent.click(await screen.findByRole("button", { name: "Have Wright merge it" }));
    expect(onAsk.mock.calls[0][0]).toContain("task-1");
    expect(container.querySelector(".subagent-changes li")?.textContent).toBe("b.pyChanged here too");
  });

  it("waits until the subagent has ended", () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue({ task_id: "task-1", items, requests: [] });
    render(panel(view(true, [{ ...apart, status: "running" }])));
    expect(screen.queryByRole("button", { name: "Merge" })).toBeNull();
  });
});
