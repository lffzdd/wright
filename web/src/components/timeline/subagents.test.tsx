import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import { applyAgentTask } from "../../reducerAgents";
import type { SubagentTimeline, TimelineItem, ViewState } from "../../types";
import { OpenSubagentContext } from "./subagentIndex";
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

describe("a subagent's preview", () => {
  it("carries the name of the work it runs as", () => {
    render(<Timeline state={view(false, [agent({ agent: "Review" })], turn([spawnCall("call-spawn")]))} />);
    expect(screen.getByRole("button", { name: /Review.*Read the routes/ })).toBeTruthy();
    expect(screen.queryByText("Subagent")).toBeNull();
  });

  it("shows a finished subagent's steps, folded, and then its answer", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([readItem]));
    const openDetail = vi.fn();
    const { container } = render(<OpenSubagentContext.Provider value={openDetail}>
      <Timeline state={view(false, [agent({})], turn([spawnCall("call-spawn")]))} />
    </OpenSubagentContext.Provider>);
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    const step = () => container.querySelector('.subagent-preview [data-call-id="child-read"] button');
    await waitFor(() => expect(step()?.getAttribute("aria-expanded")).toBe("false"));
    expect(container.querySelector(".subagent-preview [data-pin]")?.textContent?.trim()).toBe("AnswerRoutes are fine.");
    fireEvent.click(screen.getByRole("button", { name: "Open in side panel" }));
    expect(openDetail.mock.calls).toEqual([["task-1"]]);
  });

  it("has a card for each time it was called, and only what that time came to", async () => {
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([
      { id: "task", kind: "text", role: "user", text: "Read the routes" }, readItem,
      { id: "said", kind: "text", role: "user", text: "Now the tests" },
      { ...readItem, id: "later", call_id: "later" },
    ]));
    const first = { ...spawnCall("call-spawn"), arguments: { task: "Read the routes", title: "Routes" },
      output: JSON.stringify({ ok: true, data: { agent_task_id: "task-1", status: "completed", result: "Two routes." } }) };
    const second = { ...spawnCall("call-2"), arguments: { agent_task_id: "task-1", task: "Now the tests", title: "Tests" } };
    const { container } = render(<Timeline state={view(false, [agent({ title: "Tests", rounds: 2, result: "No tests." })],
      turn([first, { id: "t:more", kind: "text", role: "assistant", turn_id: "t", text: "And" }, second]))} />);
    const [before, now] = [/Subagent.*Routes/, /Subagent.*Tests.*continued/].map((name) => screen.getByRole("button", { name }));
    fireEvent.click(before);
    expect(container.querySelector(".subagent-preview")?.textContent).toBe("AnswerTwo routes.");
    fireEvent.click(before);
    fireEvent.click(now);
    await waitFor(() => expect(container.querySelector('.subagent-preview [data-call-id="later"]')).toBeTruthy());
    expect(container.querySelector('.subagent-preview [data-call-id="child-read"]')).toBeNull();
  });

  it.each(["planned", "running"])("shows every step, each once, over a record still %s", async (phase) => {
    const kept6 = Array.from({ length: 6 }, (_, at) => ({ ...readItem, id: `old-${at}`, call_id: `old-${at}` }));
    vi.spyOn(api, "subagentTimeline").mockResolvedValue(kept([...kept6, { ...readItem, phase }]));
    const state = view(true, [agent({ status: "running", result: "" })], turn([spawnCall("call-spawn")]));
    state.agents = [{ task_id: "task-1", depth: 1, content: "", status: "running", tool_call_id: "call-spawn",
      task: "Read the routes", notes: [{ before: "child-grep", text: "Now the names." }], tools: [
        { call_id: "child-read", name: "read", phase: "succeeded", arguments: { file: "routes.py" } },
        { call_id: "child-grep", name: "grep", phase: "running", arguments: { pattern: "route" } },
      ] }];
    const { container } = render(<Timeline state={state} />);
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    const lines = () => [...container.querySelectorAll(".subagent-preview .subagent-steps > *")];
    await waitFor(() => expect(lines()).toHaveLength(9));
    expect(lines().map((line) => line.textContent?.trim()).slice(-2)).toEqual(["Now the names.", "Greproute"]);
    // The record caught this call running; the stream has seen it end.
    expect(container.querySelectorAll('.subagent-preview [data-call-id="child-read"]')).toHaveLength(1);
    expect(container.querySelector('[data-call-id="child-read"] [data-status="done"]')).toBeTruthy();
  });
});

describe("subagents started together", () => {
  const calls = ["a", "b", "c"].map((id) => ({ ...spawnCall(id), arguments: { task: "x", title: `Job ${id}` } }));

  it("form one list with a count, and one stop for all that still run", () => {
    const cancel = vi.spyOn(api, "cancelSubagent").mockResolvedValue({ task_id: "", status: "running" });
    const state = view(true, [
      agent({ task_id: "1", tool_call_id: "a", status: "completed" }),
      agent({ task_id: "2", tool_call_id: "b", status: "running" }),
      agent({ task_id: "3", tool_call_id: "c", status: "running" }),
    ], turn(calls));
    state.pending_interactions = [{ request_id: "r", kind: "permission", agent_task_id: "3" }];
    const { container } = render(<Timeline state={state} />);
    expect(container.querySelectorAll(".subagent-group")).toHaveLength(1);
    expect(container.querySelector(".subagent-group-head")?.textContent)
      .toContain("3 subagents · 2 running · 1 waiting for approval · 1 done");
    expect(container.querySelectorAll(".tool-card:not(.subagent-card)")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Stop all" }));
    expect(cancel.mock.calls.map((call) => call[1])).toEqual(["2", "3"]);
  });

  it("fold under their count, and open again when one of them is pointed at", () => {
    const state = view(false, [agent({ task_id: "1", tool_call_id: "a" }), agent({ task_id: "2", tool_call_id: "b" })],
      turn(calls.slice(0, 2)));
    const { container, rerender } = render(<Timeline state={state} />);
    const cards = () => container.querySelector(".subagent-group-cards") as HTMLElement;
    expect(cards().hidden).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "2 subagents · 2 done" }));
    expect(cards().hidden).toBe(true);
    rerender(<Timeline state={state} revealCall={{ callId: "b", agentTaskId: "2", request: 1 }} />);
    expect(cards().hidden).toBe(false);
  });

  it("leave a single one as a plain card", () => {
    const { container } = render(<Timeline state={view(false, [agent({ tool_call_id: "a" })], turn([calls[0]]))} />);
    expect(container.querySelectorAll(".tool-card.subagent-card")).toHaveLength(1);
    expect(container.querySelector(".subagent-group-head")).toBeNull();
  });

  it("show how far a running one is, and for how long", () => {
    vi.spyOn(Date, "now").mockReturnValue(1_065_000);
    const state = view(true, [agent({ status: "running", result: "", steps_used: 4, total_tokens: 12_000,
      started_at: 1000, ended_at: null, tool_call_id: "a" })], turn([calls[0]]));
    const { container } = render(<Timeline state={state} />);
    expect(container.querySelector(".subagent-note")?.textContent).toBe("4 steps · 12K tokens");
    expect(container.querySelector(".subagent-card .tool-meta-part")?.textContent).toBe("1m 05s");
  });

  it("are named before they start, and an allowed approval adds no line", () => {
    const state = view(true, [], turn(calls.map((call) => ({ ...call, phase: "awaiting_approval" }))));
    state.timeline?.splice(4, 0, {
      id: "ap", kind: "approval", phase: "approved", turn_id: "t", decision: "allow",
      interaction: { request_id: "a", kind: "permission", tool_name: "spawn_agent", subject: "x" },
    } as TimelineItem);
    const { container } = render(<Timeline state={state} />);
    expect([...container.querySelectorAll(".subagent-task")].map((node) => node.textContent))
      .toEqual(["Job a", "Job b", "Job c"]);
    expect(container.querySelectorAll('.subagent-card[data-status="warn"]')).toHaveLength(3);
    expect(container.querySelector(".perm-done")).toBeNull();
  });

  it("leave a call that never started a subagent as a failed call with its reason", () => {
    const refused = { ...calls[0], phase: "failed", result: { ok: false, err: "too many agents" } };
    const { container } = render(<Timeline state={view(true, [], turn([refused]))} />);
    expect(container.querySelector(".subagent-card")).toBeNull();
    expect(container.querySelector('[data-call-id="a"] .tool-card')).toBeTruthy();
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
    expect(card.querySelector(".subagent-note")?.textContent).toContain("Stopped along with its parent");
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the routes/ }));
    await waitFor(() => expect(container.querySelector(".subagent-body")).toBeTruthy());
    expect(container.querySelector(".subagent-body")?.textContent).not.toContain("Work done so far");
    expect(container.querySelector(".subagent-answer")).toBeNull();
  });

  it("says when the person stopped it, in the interface's words", () => {
    const { container } = render(<Timeline state={view(false, [agent({ status: "cancelled", result: "",
      error: "Stopped by the user" })], turn([spawnCall("call-spawn")]))} />);
    expect(container.querySelector(".subagent-note")?.textContent).toBe("You stopped it");
  });

  it.each([["cancelled", 0], ["failed", 1]])("counts one that %s as %i failed in the turn's line", (status, count) => {
    const reads = ["r1", "r2", "r3"].map((id) => ({ ...readItem, id, call_id: id }));
    const { container } = render(<Timeline state={view(false, [agent({ status, error: "x", result: "" })],
      turn([cancelledSpawn, ...reads]))} />);
    expect(container.querySelector(".process-fold-head")).toBeTruthy();
    expect(container.querySelectorAll(".process-fold-failed")).toHaveLength(count);
  });

  it("says it ran out of steps rather than failed", () => {
    const { container } = render(<Timeline state={view(false, [agent({ status: "failed", steps_used: 20, result: "",
      error: "Child Agent did not finish (status=failed, steps=20/20)" })], turn([spawnCall("call-spawn")]))} />);
    const card = container.querySelector(".subagent-card") as HTMLElement;
    expect(card.dataset.status).toBe("warn");
    expect(card.textContent).toContain("Out of steps");
    expect(card.textContent).toContain("Used all 20 steps");
    expect(card.textContent).not.toContain("status=failed");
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
});

describe("a subagent that failed for a common reason", () => {
  afterEach(() => setLocale("en"));
  const failed = {
    status: "failed", error: "Child Agent did not finish (status=failed, steps=20/20)", steps_used: 20, result: "",
  };
  const coded = { ...failed, error_code: "error.key_refused", error_params: { model: "local/m" } };
  const note = (item: Saved, live?: Record<string, unknown>) => {
    let state = view(true, [item], turn([spawnCall("call-spawn")]));
    if (live) state = applyAgentTask(state, live);
    const { container } = render(<Timeline state={state} />);
    return container.querySelector(".subagent-note")?.textContent;
  };

  it("says why and what to do, in the interface language", () => {
    setLocale("zh-CN");
    expect(note(agent(coded))).toMatch(/^厂商拒绝了 local\/m 的 Key 或登录。在“设置 > 模型”/);
  });

  it("says it as soon as the parent reports the failure", () => {
    expect(note(agent({ status: "running" }), { ...coded, task_id: "task-1", tool_call_id: "call-spawn" }))
      .toMatch(/^The provider refused the key or sign-in for local\/m\./);
  });

  it("keeps the words of a session saved before there were codes", () => {
    expect(note(agent({ ...failed, error: "odd reason" }))).toBe("odd reason");
  });
});
