import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { SubagentTimeline, TimelineItem, ViewState } from "../../types";
import { Timeline } from "./Timeline";

beforeAll(() => { Element.prototype.scrollTo = vi.fn(); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

type Saved = NonNullable<ViewState["subagents"]>[number];

function view(active: boolean, subagents: Saved[], timeline: TimelineItem[]): ViewState {
  return {
    stream_id: "s", last_seq: 0, seen: [], connection: "connected",
    session: { session_id: "session", status: "idle", active, project_id: "proj" },
    history: [], timeline, active_turn: null, plan: {}, pending_interactions: [],
    notices: [], queued_commands: [], queue_depth: 0, subagents,
    usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null,
      request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
      context_tokens: null, context_limit: null },
  };
}

const turn = (calls: TimelineItem[]): TimelineItem[] => [
  { id: "t:user", kind: "text", role: "user", turn_id: "t", text: "Delegate" },
  ...calls,
  { id: "t:reply", kind: "text", role: "assistant", turn_id: "t", text: "Done" },
];
const spawnCall = (id: string): TimelineItem => ({
  id, call_id: id, kind: "tool", name: "spawn_agent", phase: "succeeded", turn_id: "t", arguments: { task: "x" },
});
const agent = (overrides: Partial<Saved>): Saved => ({
  task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed",
  task: "Read the routes", steps_used: 3, step_budget: 20, total_tokens: 12000, error: "", result: "Routes are fine.",
  ...overrides,
});
const kept = (items: TimelineItem[], requests: string[] = []): SubagentTimeline => ({ task_id: "task-1", items, requests });
const readItem: TimelineItem = {
  id: "child-read", call_id: "child-read", kind: "tool", name: "read", phase: "succeeded",
  arguments: { file: "routes.py" }, result: { ok: true, data: { content: "1\troute" } },
};

describe("a subagent's own steps", () => {
  it("loads what a saved subagent did when its card opens, with its answer shown once", async () => {
    const load = vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([
      { id: "c:user", kind: "text", role: "user", text: "Read the routes" },
      readItem,
      { id: "c:mid", kind: "text", role: "assistant", text: "Checking the routes file." },
      { id: "c:end", kind: "text", role: "assistant", text: "Routes are fine." },
    ]));
    const { container } = render(<Timeline state={view(false, [agent({})], turn([spawnCall("call-spawn")]))} />);
    expect(load).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    await waitFor(() => expect(container.querySelector('.subagent-body [data-call-id="child-read"]')).toBeTruthy());
    expect(load).toHaveBeenCalledWith("session", "task-1", "proj");
    const body = container.querySelector(".subagent-body") as HTMLElement;
    expect(body.querySelector(".subagent-step-text")?.textContent).toContain("Checking the routes file.");
    expect(body.textContent?.match(/Routes are fine\./g)).toHaveLength(1);
    expect(container.querySelector(".subagent-meta")?.textContent).toBe("3/20 steps · 12k tokens");
  });

  it("adds calls streamed after the load without showing one twice", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([readItem]));
    const state = view(true, [agent({ status: "running", result: "" })], turn([spawnCall("call-spawn")]));
    state.agents = [{ task_id: "task-1", depth: 1, content: "", status: "running", tool_call_id: "call-spawn",
      task: "Read the routes", tools: [
        { call_id: "child-read", name: "read", phase: "succeeded", arguments: { file: "routes.py" } },
        { call_id: "child-grep", name: "grep", phase: "running", arguments: { pattern: "route" } },
      ] }];
    const { container } = render(<Timeline state={state} />);
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    await waitFor(() => expect(container.querySelector('.subagent-body [data-call-id="child-grep"]')).toBeTruthy());
    expect(container.querySelectorAll('.subagent-body [data-call-id="child-read"]')).toHaveLength(1);
  });

  it("shows a subagent's cost with its progress", () => {
    render(<Timeline state={view(false, [agent({ cost_usd: 0.0123 })], turn([spawnCall("call-spawn")]))} />);
    expect(document.querySelector(".subagent-meta")?.textContent).toContain("$0.0123");
  });
});

describe("stopping a subagent", () => {
  it("offers stop only while it runs in an open session, and asks once", async () => {
    const cancel = vi.spyOn(api, "cancelSubagent").mockResolvedValue({ task_id: "task-1", status: "running" });
    const { rerender } = render(<Timeline state={view(true, [agent({ status: "running" })], turn([spawnCall("call-spawn")]))} />);
    const stop = screen.getByRole("button", { name: "Stop this subagent" });
    fireEvent.click(stop);
    expect(cancel).toHaveBeenCalledWith("session", "task-1");
    expect(stop).toHaveProperty("disabled", true);
    rerender(<Timeline state={view(true, [agent({ status: "cancelled" })], turn([spawnCall("call-spawn")]))} />);
    expect(screen.queryByRole("button", { name: "Stop this subagent" })).toBeNull();
    rerender(<Timeline state={view(false, [agent({ status: "running" })], turn([spawnCall("call-spawn")]))} />);
    expect(screen.queryByRole("button", { name: "Stop this subagent" })).toBeNull();
  });
});

describe("the side view", () => {
  it("shows one subagent beside the conversation and opens its model requests", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([readItem], ["req-1", "req-2"]));
    const recorded = vi.spyOn(api, "recordedRequest").mockRejectedValue(new Error("not needed here"));
    render(<Timeline state={view(true, [agent({})], turn([spawnCall("call-spawn")]))} />);
    fireEvent.click(screen.getByRole("button", { name: "Open in side view" }));
    const sheet = await screen.findByRole("dialog");
    await waitFor(() => expect(sheet.querySelector('[data-call-id="child-read"]')).toBeTruthy());
    expect(within(sheet).getByText("Routes are fine.")).toBeTruthy();
    fireEvent.click(within(sheet).getByRole("button", { name: "Model requests" }));
    await waitFor(() => expect(recorded).toHaveBeenCalledWith("session", "req-2"));
    fireEvent.keyDown(sheet, { key: "Escape" });
    expect(screen.queryByText("Routes are fine.", { selector: ".subagent-sheet *" })).toBeTruthy();
  });

  it("closes on Escape", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([]));
    render(<Timeline state={view(false, [agent({})], turn([spawnCall("call-spawn")]))} />);
    fireEvent.click(screen.getByRole("button", { name: "Open in side view" }));
    fireEvent.keyDown(await screen.findByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("a subagent started by a subagent", () => {
  const nested = () => view(false, [
    agent({}),
    agent({ task_id: "task-2", parent_id: "task-1", tool_call_id: "child-spawn", depth: 2, task: "Dig deeper",
      result: "Deep." }),
  ], turn([spawnCall("call-spawn")]));

  it("sits inside its parent's card, under the call that started it", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([spawnCall("child-spawn")]));
    const { container } = render(<Timeline state={nested()} />);
    expect(container.querySelectorAll(".subagent-card")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    await waitFor(() => expect(container.querySelector('.subagent-body [data-agent-task-id="task-2"]')).toBeTruthy());
  });

  it("opens its parent when revealed", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([spawnCall("child-spawn")]));
    const { container, rerender } = render(<Timeline state={nested()} revealCall={null} />);
    rerender(<Timeline state={nested()} revealCall={{ callId: "call-spawn", agentTaskId: "task-2", request: 1 }} />);
    await waitFor(() => expect(container.querySelector('[data-agent-task-id="task-2"] .subagent-card.open')).toBeTruthy());
  });
});
