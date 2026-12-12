import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
    expect(container.querySelector(".subagent-meta")?.textContent).toBe("3 steps · 12k tokens");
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

describe("naming a subagent", () => {
  it("uses the title the model gave it", () => {
    render(<Timeline state={view(false, [agent({ title: "Map the routes" })], turn([spawnCall("call-spawn")]))} />);
    expect(document.querySelector(".subagent-task")?.textContent).toBe("Map the routes");
  });

  it("falls back to the task's first sentence without paths", () => {
    const task = "In the current working directory (/private/tmp/ws/subagent-ds), run `python3 main.py` "
      + "and report the output. Be concise.";
    render(<Timeline state={view(false, [agent({ task })], turn([spawnCall("call-spawn")]))} />);
    expect(document.querySelector(".subagent-task")?.textContent).toBe("Run `python3 main.py` and report the output");
    cleanup();
    const inside = "Read the file named calc.py in the current working directory (/tmp/ws). List its functions.";
    render(<Timeline state={view(false, [agent({ task: inside })], turn([spawnCall("call-spawn")]))} />);
    expect(document.querySelector(".subagent-task")?.textContent).toBe("Read the file named calc.py");
  });
});

describe("a subagent that did not finish", () => {
  const cancelledSpawn: TimelineItem = {
    ...spawnCall("call-spawn"), phase: "failed",
    result: { ok: false, err: "cancelled", data: { agent_task_id: "task-1", status: "cancelled" } },
  };
  const stopped = () => view(false, [agent({ status: "cancelled", error: "parent_cancelled",
    result: "Stopped before finishing. Work done so far: called shell" })], turn([cancelledSpawn]));

  it("shows why it stopped, in words, and no answer", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([]));
    const { container } = render(<Timeline state={stopped()} />);
    const card = container.querySelector(".subagent-card") as HTMLElement;
    expect(card.dataset.status).toBe("stopped");
    expect(card.querySelector(".subagent-meta")?.textContent).toContain("Stopped along with its parent");
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    await waitFor(() => expect(container.querySelector(".subagent-body")).toBeTruthy());
    expect(container.querySelector(".subagent-body")?.textContent).not.toContain("Work done so far");
    expect(container.querySelector(".subagent-answer")).toBeNull();
  });

  it("does not mark the spawn_agent call that started it as failed", () => {
    const { container } = render(<Timeline state={stopped()} />);
    const spawn = container.querySelector('[data-call-id="call-spawn"] .tool-card') as HTMLElement;
    expect(spawn.dataset.status).toBe("cancelled");
    expect(spawn.querySelector(".fail-pill")).toBeNull();
  });

  it("keeps its own approvals out of the parent's transcript", () => {
    const state = view(false, [agent({})], turn([spawnCall("call-spawn")]));
    state.timeline?.splice(2, 0, {
      id: "ap-1", kind: "approval", phase: "cancelled", turn_id: "t", decision: "abort",
      interaction: { request_id: "r", kind: "permission", tool_name: "shell", command: "python3 main.py",
        agent_task_id: "task-1" },
    } as TimelineItem);
    const { container } = render(<Timeline state={state} />);
    expect(container.querySelector(".perm-done")).toBeNull();
  });
});

describe("controls on the card", () => {
  it("offers Stop only while it runs in an open session, and asks once", () => {
    const cancel = vi.spyOn(api, "cancelSubagent").mockResolvedValue({ task_id: "task-1", status: "running" });
    const running = (active: boolean, status = "running") => view(active, [agent({ status })], turn([spawnCall("call-spawn")]));
    const { rerender } = render(<Timeline state={running(true)} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(cancel).toHaveBeenCalledWith("session", "task-1");
    expect(screen.getByRole("button", { name: "Stopping…" })).toHaveProperty("disabled", true);
    rerender(<Timeline state={running(true, "cancelled")} />);
    expect(screen.queryByRole("button", { name: /^Stop/ })).toBeNull();
    rerender(<Timeline state={running(false)} />);
    expect(screen.queryByRole("button", { name: /^Stop/ })).toBeNull();
  });

  it("opens the subagent's model requests from its card in an open session", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([readItem], ["req-1", "req-2"]));
    const recorded = vi.spyOn(api, "recordedRequest").mockRejectedValue(new Error("not needed here"));
    render(<Timeline state={view(true, [agent({})], turn([spawnCall("call-spawn")]))} />);
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Model requests (2)" }));
    await waitFor(() => expect(recorded).toHaveBeenCalledWith("session", "req-2"));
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
