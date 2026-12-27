import { describe, expect, it } from "vitest";
import { applyEvent } from "./reducer";
import type { UiEvent, ViewState } from "./types";

const state: ViewState = {
  stream_id: "stream",
  last_seq: 0,
  session: { session_id: "abc", status: "idle", active: true },
  history: [],
  active_turn: null,
  plan: { steps: [] },
  pending_interactions: [],
  notices: [],
  queued_commands: [],
  queue_depth: 0,
  usage: {
    prompt_tokens: 0,
    completion_tokens: 0,
    total_tokens: 0,
    request_prompt_tokens: 0,
    request_completion_tokens: 0,
    request_total_tokens: 0,
    context_tokens: 0,
    context_limit: 100,
  },
  seen: [],
  connection: "connected",
  agents: [],
  resync: false,
};

function event(seq: number, type: string, payload: Record<string, unknown>, turn_id = "abc:1"): UiEvent {
  return { version: 2, stream_id: "stream", event_id: `event-${seq}`, seq, emitted_at: "now", project_id: "project", session_id: "abc", turn_id, type, payload };
}

describe("UI event reducer", () => {
  it("times a streamed thought from its first piece to the next step, by the events' clocks", () => {
    const at = (seq: number, type: string, payload: Record<string, unknown>, emitted: string) => (
      { ...event(seq, type, payload), emitted_at: emitted });
    let next = applyEvent({ ...state, timeline: [] }, at(1, "turn.started", { prompt: "go" }, "2026-12-06T10:00:00.000Z"));
    next = applyEvent(next, at(2, "reasoning.delta", { piece: "Look " }, "2026-12-06T10:00:01.000Z"));
    next = applyEvent(next, at(3, "reasoning.delta", { piece: "first." }, "2026-12-06T10:00:02.500Z"));
    const thought = () => next.timeline!.find((item) => item.kind === "reasoning")!;
    expect(thought().duration_ms).toBeUndefined();
    next = applyEvent(next, at(4, "tool.planned", { call_id: "c", name: "read", arguments: {} }, "2026-12-06T10:00:04.250Z"));
    expect(thought().duration_ms).toBe(3250);
    expect(thought().text).toBe("Look first.");
  });

  it("times a live tool from running to finished, leaving out the wait for approval", () => {
    const at = (seq: number, type: string, payload: Record<string, unknown>, emitted: string) => (
      { ...event(seq, type, payload), emitted_at: emitted });
    let next = applyEvent({ ...state, timeline: [] }, at(1, "turn.started", { prompt: "go" }, "2026-12-06T10:00:00.000Z"));
    next = applyEvent(next, at(2, "tool.planned", { call_id: "c", name: "shell", arguments: {} }, "2026-12-06T10:00:01.000Z"));
    next = applyEvent(next, at(3, "tool.awaiting_approval", { call_id: "c", name: "shell" }, "2026-12-06T10:00:01.100Z"));
    next = applyEvent(next, at(4, "tool.running", { call_id: "c", name: "shell" }, "2026-12-06T10:00:09.000Z"));
    next = applyEvent(next, at(5, "tool.output", { call_id: "c", output: "ok" }, "2026-12-06T10:00:09.200Z"));
    const tool = () => next.timeline!.find((item) => item.id === "c")!;
    expect(tool().duration_ms).toBeUndefined();
    next = applyEvent(next, at(6, "tool.finished", { call_id: "c", name: "shell", ok: true }, "2026-12-06T10:00:09.750Z"));
    expect(tool().duration_ms).toBe(750);
  });

  it("places a message sent mid-turn in the running turn and takes it off the queue", () => {
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "migrate", command_id: "c1" }));
    next = applyEvent(next, event(2, "command.accepted", { command: "turn.submit", command_id: "c2", prompt: "skip B", queued: true }));
    next = applyEvent(next, event(3, "content.delta", { piece: "Working on A" }));
    expect(next.queued_commands.map((item) => item.command_id)).toEqual(["c2"]);
    next = applyEvent(next, event(4, "turn.interjected", { command_id: "c2", prompt: "skip B", message_index: 5 }));
    next = applyEvent(next, event(5, "content.delta", { piece: "Skipping B" }));
    expect(next.queued_commands).toEqual([]);
    expect(next.queue_depth).toBe(0);
    expect(next.active_turn?.prompt).toBe("migrate");
    expect(next.timeline?.map((item) => [item.role, item.text, item.interjection ?? false])).toEqual([
      ["user", "migrate", false],
      ["assistant", "Working on A", false],
      ["user", "skip B", true],
      ["assistant", "Skipping B", false],
    ]);
  });

  it("replaces a streamed draft with the final content", () => {
    let next = applyEvent(state, event(1, "turn.started", { prompt: "hello" }));
    next = applyEvent(next, event(2, "content.delta", { piece: "dra" }));
    next = applyEvent(next, event(3, "content.delta", { piece: "ft" }));
    next = applyEvent(next, event(4, "content.final", { content: "settled" }));
    expect(next.active_turn?.content).toBe("settled");
    expect(next.history).toHaveLength(0);
  });

  it("merges concurrent tools by call_id", () => {
    let next = applyEvent(state, event(1, "turn.started", { prompt: "go" }));
    next = applyEvent(next, event(2, "tool.planned", { call_id: "a", name: "read" }));
    next = applyEvent(next, event(3, "tool.awaiting_approval", { call_id: "b", name: "search" }));
    next = applyEvent(next, event(4, "tool.running", { call_id: "b", name: "search" }));
    next = applyEvent(next, event(5, "tool.finished", { call_id: "b", name: "search", ok: true, data: 2 }));
    expect(next.active_turn?.tools.map((tool) => tool.call_id)).toEqual(["a", "b"]);
    expect(next.active_turn?.tools[1].ok).toBe(true);
    expect(next.active_turn?.tools[0].phase).toBe("planned");
    expect(next.active_turn?.tools[1].phase).toBe("succeeded");
  });

  it("keeps registered artifact references on completed tool events", () => {
    let next = applyEvent(state, event(1, "turn.started", { prompt: "make a report" }));
    next = applyEvent(next, event(2, "tool.finished", {
      call_id: "report", name: "write_report", ok: true,
      artifacts: [{ id: "artifact-1", name: "report.md", media_type: "text/markdown", size: 42 }],
    }));
    expect(next.active_turn?.tools[0].artifacts).toEqual([
      { id: "artifact-1", name: "report.md", media_type: "text/markdown", size: 42 },
    ]);
  });

  it("deduplicates event ids", () => {
    const delta = event(1, "turn.started", { prompt: "once" });
    const once = applyEvent(state, delta);
    expect(applyEvent(once, delta)).toBe(once);
  });

  it.each([true, false])("keeps only the snapshot ToolResult envelope after tool.finished (ok=%s)", (ok) => {
    const artifact = { id: "art-1", name: "report.md", media_type: "text/markdown", size: 42 };
    const result = {
      ok, err: ok ? "" : "failed", data: { output: "report" }, summary: "Report",
      content: [{ type: "text", text: "report" }], artifacts: [artifact],
      retention: "instruction", retention_key: "report", display: { objective: "g", steps: [] },
    };
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "report" }));
    next = applyEvent(next, event(2, "tool.running", { call_id: "c", name: "write_report", arguments: { path: "report.md" } }));
    next = applyEvent(next, event(3, "tool.finished", {
      call_id: "c", name: "write_report", arguments: { path: "report.md" }, phase: "running",
      storage_path: "private/report.md", agent_depth: 0, ...result,
      artifacts: [{ ...artifact, storage_path: "private/report.md" }],
    }));
    const tool = next.timeline?.find((item) => item.call_id === "c");
    expect(tool?.result).toEqual(result);
    expect(tool?.phase).toBe(ok ? "succeeded" : "failed");
    expect(tool?.arguments).toEqual({ path: "report.md" });
    next = applyEvent(next, event(4, "tool.output", { call_id: "c", output: "tail" }));
    expect(next.timeline?.find((item) => item.call_id === "c")?.result).toEqual(result);
    next = applyEvent(next, event(5, "turn.completed", {}));
    expect(next.timeline?.find((item) => item.call_id === "c")?.result).toEqual(result);
  });

  it("applies the reasoning effort from session.status_changed", () => {
    const next = applyEvent(state, event(1, "session.status_changed", { session_id: "abc", reasoning_effort: "high" }));
    expect(next.session.reasoning_effort).toBe("high");
  });

  it("applies model from session.status_changed", () => {
    const next = applyEvent(state, event(1, "session.status_changed", { session_id: "abc", model: "gpt-4o-mini" }));
    expect(next.session.model).toBe("gpt-4o-mini");
    expect(next.session.status).toBe("idle");
  });

  it("shows a directory queue without treating it as a running turn", () => {
    const next = applyEvent(state, event(1, "session.status_changed", {
      session_id: "abc",
      lifecycle: "open",
      execution: "queued",
      queue_reason: "waiting for session abc to finish in this directory",
    }));
    expect(next.session.execution).toBe("queued");
    expect(next.session.status).toBe("queued");
    expect(next.session.queue_reason).toContain("this directory");
    expect(next.active_turn).toBeNull();
  });

  it("ignores a history request without mixing sessions", () => {
    const next = applyEvent(state, event(1, "session.history_requested", { max_turns: 5 }));
    expect(next.history).toEqual([]);
    expect(next.last_seq).toBe(1);
    const other = applyEvent(next, event(2, "content.delta", { piece: "no" }, "other:1"));
    const isolated = { ...event(2, "content.delta", { piece: "no" }), session_id: "other-session" };
    expect(applyEvent(next, isolated)).toBe(next);
    expect(other.last_seq).toBe(2);
  });

  it("keeps request and task usage separate", () => {
    let next = applyEvent(state, event(1, "usage.request", { prompt_tokens: 10, completion_tokens: 2, total_tokens: 12 }));
    next = applyEvent(next, event(2, "usage.task", { prompt_tokens: 30, completion_tokens: 7, total_tokens: 37 }));
    expect(next.usage.request_prompt_tokens).toBe(10);
    expect(next.usage.request_total_tokens).toBe(12);
    expect(next.usage.prompt_tokens).toBe(30);
    expect(next.usage.total_tokens).toBe(37);
  });

  it("follows the goal of the session", () => {
    const goal = { id: "g", objective: "All tests pass", status: "active" };
    const next = applyEvent(state, event(1, "session.goal_updated", { goal }));
    expect(next.session.goal).toEqual(goal);
    expect(applyEvent(next, event(2, "session.goal_updated", { goal: null })).session.goal).toBeNull();
  });

  it("replaces the MCP server list when the session reports a change", () => {
    const servers = [{ name: "github", status: "disabled", tool_count: 14, tokens: 0, error: null, toggleable: true }];
    const next = applyEvent(state, event(1, "session.mcp_updated", { mcp_servers: servers }));
    expect(next.mcp_servers).toEqual(servers);
  });

  it("replaces the project's hooks when they are answered for", () => {
    const hooks = { status: "approved", files: [".claude/settings.json"], hooks: [], problems: [] };
    const next = applyEvent(state, event(1, "session.hooks_updated", { project_hooks: hooks }));
    expect(next.project_hooks).toEqual(hooks);
  });

  it("keeps cache hits and cost from task usage, and keeps them when a later event omits them", () => {
    let next = applyEvent(state, event(1, "usage.task", { prompt_tokens: 30 }));
    expect(next.usage.cache_read_tokens).toBeNull();
    expect(next.usage.cost_usd).toBeNull();
    next = applyEvent(next, event(2, "usage.task", { prompt_tokens: 40, cache_read_tokens: 25, cost_usd: 0.12 }));
    next = applyEvent(next, event(3, "usage.task", { prompt_tokens: 50 }));
    expect(next.usage.cache_read_tokens).toBe(25);
    expect(next.usage.cost_usd).toBe(0.12);
  });

  it("keeps a notice about the opening for the first turn only", () => {
    let next = applyEvent(state, event(1, "system.notice", { text: "a rule does nothing", kind: "opening" }));
    next = applyEvent(next, event(2, "turn.started", { prompt: "go" }));
    expect(next.notices.map((item) => item.text)).toEqual(["a rule does nothing"]);
    next = applyEvent(next, event(3, "turn.started", { prompt: "more" }, "abc:2"));
    expect(next.notices).toEqual([]);
  });

  it("surfaces notices, checkpoint errors, and rejected commands", () => {
    let next = applyEvent(state, event(1, "system.notice", { text: "status output" }));
    next = applyEvent(next, event(2, "system.checkpoint_error", { error: "disk full" }));
    next = applyEvent(next, event(3, "command.rejected", { reason: "no longer pending" }));
    expect(next.notices.map((item) => item.text)).toEqual([
      "status output",
      "Checkpoint failed: disk full",
      "no longer pending",
    ]);
  });

  it("tracks queued commands and exposes turn failures", () => {
    let next = applyEvent(state, event(1, "command.accepted", { command: "turn.submit", command_id: "one", prompt: "queued", queued: true }));
    expect(next.queue_depth).toBe(1);
    expect(next.queued_commands).toEqual([{ command_id: "one", prompt: "queued" }]);
    next = applyEvent(next, event(2, "turn.started", { prompt: "queued", command_id: "one" }));
    expect(next.queue_depth).toBe(0);
    next = applyEvent(next, event(3, "turn.failed", { error: "provider unavailable" }));
    expect(next.history.at(-1)?.assistant).toContain("provider unavailable");
    expect(next.notices.at(-1)?.text).toContain("provider unavailable");
  });

  it("removes one queued command without cancelling the others", () => {
    let next = applyEvent(state, event(1, "command.accepted", { command: "turn.submit", command_id: "one", prompt: "first", queued: true }));
    next = applyEvent(next, event(2, "command.accepted", { command: "turn.submit", command_id: "two", prompt: "second", queued: true }));
    next = applyEvent(next, event(3, "command.accepted", { command: "turn.cancel_queued", target_command_id: "one" }));
    expect(next.queued_commands).toEqual([{ command_id: "two", prompt: "second" }]);
  });

  it("ignores a stale sequence and asks for resync on a gap", () => {
    const started = applyEvent(state, event(1, "turn.started", { prompt: "keep" }));
    const stale = applyEvent(started, event(1, "content.final", { content: "old" }));
    expect(stale).toBe(started);
    expect(stale.active_turn?.content).toBe("");
    const gapped = applyEvent(started, event(3, "content.delta", { piece: "skipped" }));
    expect(gapped.resync).toBe(true);
    expect(gapped.last_seq).toBe(1);
    expect(gapped.active_turn?.content).toBe("");
  });

  it("does not apply another session or an old event version", () => {
    const other = event(1, "content.final", { content: "nope" });
    other.session_id = "other";
    expect(applyEvent({ ...state, active_turn: { prompt: "", attachments: [], reasoning: "", content: "root", tools: [] } }, other).active_turn?.content).toBe("root");
    const old = event(1, "turn.started", { prompt: "old" });
    old.version = 1;
    expect(applyEvent(state, old).resync).toBe(true);
    expect(applyEvent(state, old).active_turn).toBeNull();
  });

  it("keeps child content, tools, and usage off the root turn", () => {
    let next = applyEvent(state, event(1, "turn.started", { prompt: "parent" }));
    next = applyEvent(next, event(2, "content.final", { content: "root answer" }));
    next = applyEvent(next, event(3, "content.final", { content: "child answer", agent_depth: 1, agent_task_id: "task-1" }));
    next = applyEvent(next, event(4, "tool.finished", { call_id: "child-call", name: "read", ok: true, agent_depth: 1, agent_task_id: "task-1" }));
    next = applyEvent(next, event(5, "usage.request", { prompt_tokens: 9, completion_tokens: 1, total_tokens: 10, agent_depth: 1, agent_task_id: "task-1" }));
    next = applyEvent(next, event(6, "interaction.requested", { request_id: "perm-1", kind: "permission", tool_name: "read", agent_task_id: "task-1", agent_depth: 1 }));
    expect(next.active_turn?.content).toBe("root answer");
    expect(next.active_turn?.tools).toEqual([]);
    expect(next.usage.request_total_tokens).toBe(0);
    // What it said before the call keeps its place above that call.
    expect(next.agents?.[0].notes).toEqual([{ before: "child-call", text: "child answer" }]);
    expect(next.agents?.[0].content).toBe("");
    expect(next.agents?.[0].tools[0].call_id).toBe("child-call");
    expect(next.agents?.[0].request_usage?.total_tokens).toBe(10);
    expect(next.pending_interactions[0].request_id).toBe("perm-1");
  });

  it("tracks a subagent's lifecycle from the parent's task updates, not as a notice", () => {
    const task = { type: "agent_task", task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1,
      task: "read the backend", status: "running", steps: 0, step_budget: 20, usage: 0, error: "" };
    let next = applyEvent(state, event(1, "turn.started", { prompt: "parent" }));
    next = applyEvent(next, event(2, "task.updated", task));
    next = applyEvent(next, event(3, "content.final", { content: "partial", agent_depth: 1, agent_task_id: "task-1" }));
    expect(next.agents?.[0]).toMatchObject({ status: "running", tool_call_id: "call-spawn", task: "read the backend" });
    next = applyEvent(next, event(4, "task.updated", { ...task, status: "cancelled", steps: 17, usage: 513207,
      error: "budget exhausted" }));
    expect(next.agents).toHaveLength(1);
    expect(next.agents?.[0]).toMatchObject({
      status: "cancelled", steps: 17, step_budget: 20, total_tokens: 513207, error: "budget exhausted", content: "partial",
    });
    expect(next.subagents).toEqual([expect.objectContaining({ task_id: "task-1", status: "cancelled", steps_used: 17 })]);
    expect(next.notices).toEqual([]);
  });

  it("gives a finished turn's messages their saved ids so fork and edit work at once", () => {
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "go" }));
    next = applyEvent(next, event(2, "content.final", { content: "first" }));
    next = applyEvent(next, event(3, "turn.interjected", { prompt: "also this", command_id: "cmd-2" }));
    next = applyEvent(next, event(4, "content.final", { content: "second" }));
    next = applyEvent(next, event(5, "turn.completed", { message_ids: [
      { id: "msg_4", role: "user" }, { id: "msg_5", role: "assistant" },
      { id: "msg_7", role: "user" }, { id: "msg_8", role: "assistant" },
    ] }, "run-1"));
    const texts = next.timeline?.filter((item) => item.kind === "text").map((item) => [item.id, item.text]);
    expect(texts).toEqual([["msg_4", "go"], ["msg_5", "first"], ["msg_7", "also this"], ["msg_8", "second"]]);
  });

  it("shows the work of a turn nobody typed, behind what started it", () => {
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", {
      prompt: "", wake: { name: "command", text: "npm test" },
    }, "abc:4"));
    expect(next.active_turn?.turn_id).toBe("abc:4");
    next = applyEvent(next, event(2, "tool.finished", { call_id: "call-a", name: "read", ok: true }, "abc:4"));
    next = applyEvent(next, event(3, "content.delta", { piece: "All passed." }, "abc:4"));
    next = applyEvent(next, event(4, "turn.completed", { turn_elapsed_ms: 1200 }, "step-9"));
    expect(next.timeline).toMatchObject([
      { kind: "wake", name: "command", text: "npm test", turn_id: "abc:4" },
      { kind: "tool", call_id: "call-a" },
      { kind: "text", role: "assistant", text: "All passed.", turn_elapsed_ms: 1200 },
    ]);
    expect(next.active_turn).toBeNull();
  });

  it("keeps live ids for a role whose saved ids do not line up", () => {
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "go" }));
    next = applyEvent(next, event(2, "content.delta", { piece: "partial" }));
    next = applyEvent(next, event(3, "turn.failed", { error: "boom", message_ids: [{ id: "msg_1", role: "user" }] }));
    const ids = next.timeline?.filter((item) => item.kind === "text").map((item) => item.id);
    expect(ids).toEqual(["msg_1", "abc:1:assistant:0"]);
  });

  it("keeps tools and separate turns when the user text repeats", () => {
    let next = applyEvent(state, event(1, "turn.started", { prompt: "继续" }, "turn-a"));
    next = applyEvent(next, event(2, "tool.finished", { call_id: "call-a", name: "read", ok: true, artifacts: [{ id: "art-1", name: "a.txt", media_type: "text/plain", size: 1 }] }));
    next = applyEvent(next, event(3, "turn.completed", { run_id: "run-a" }, "turn-a"));
    next = applyEvent(next, event(4, "turn.started", { prompt: "继续" }, "turn-b"));
    next = applyEvent(next, event(5, "turn.cancelled", {}, "turn-b"));
    expect(next.history).toHaveLength(2);
    expect(next.history[0].turn_id).toBe("turn-a");
    expect(next.history[0].tools?.[0].artifacts?.[0].id).toBe("art-1");
    expect(next.history[1].status).toBe("cancelled");
    expect(next.history[1].assistant).toBe("Turn cancelled.");
  });

  it("updates a snapshot timeline when the approval resolves and the tool finishes", () => {
    const waiting: ViewState = {
      ...state,
      pending_interactions: [{ request_id: "perm-1", kind: "permission" }],
      timeline: [
        { id: "user-1", kind: "text", role: "user", text: "write the note" },
        { id: "call-1", kind: "edit", name: "write", phase: "pending" },
        { id: "perm-1", kind: "approval", phase: "pending", interaction: { request_id: "perm-1", kind: "permission" } },
      ],
    };
    let next = applyEvent(waiting, event(1, "interaction.resolved", { request_id: "perm-1" }));
    expect(next.pending_interactions).toEqual([]);
    expect(next.timeline?.some((item) => item.kind === "approval")).toBe(false);
    next = applyEvent(next, event(2, "turn.started", { prompt: "write the note" }));
    next = applyEvent(next, event(3, "tool.finished", { call_id: "call-1", name: "write", ok: true, data: { path: "note.txt" } }));
    next = applyEvent(next, event(4, "content.final", { content: "Preview turn completed." }));
    next = applyEvent(next, event(5, "turn.completed", {
      run_id: "run-1",
      turn_elapsed_ms: 21000,
      model_turns: 2,
      turn_usage: { input_tokens: 21000, output_tokens: 3900, cost_usd: 0.12 },
    }));
    expect(next.timeline?.find((item) => item.id === "call-1")?.phase).toBe("succeeded");
    expect(next.timeline?.some((item) => item.text === "Preview turn completed.")).toBe(true);
    const last = next.timeline?.at(-1);
    expect(last?.turn_elapsed_ms).toBe(21000);
    expect(last?.model_turns).toBe(2);
    expect(last?.turn_usage).toEqual({ input_tokens: 21000, output_tokens: 3900, cost_usd: 0.12 });
    expect(next.active_turn).toBeNull();
  });

  it("keeps an allowed prompt as a compact record and drops a denied one", () => {
    const waiting: ViewState = {
      ...state,
      pending_interactions: [{ request_id: "perm-1", kind: "permission", command: "pnpm test" }],
      timeline: [
        { id: "call-1", kind: "shell", name: "shell", phase: "awaiting_approval" },
        { id: "perm-1", kind: "approval", phase: "pending", interaction: { request_id: "perm-1", kind: "permission" } },
      ],
    };
    const allowed = applyEvent(waiting, event(1, "interaction.resolved", { request_id: "perm-1", status: "approved", choice: "allow_once" }));
    expect(allowed.pending_interactions).toEqual([]);
    expect(allowed.timeline?.find((item) => item.id === "perm-1")).toMatchObject({
      kind: "approval", phase: "approved", decision: "allow",
      interaction: { command: "pnpm test" },
    });
    const remembered = applyEvent({ ...waiting, last_seq: 0, seen: [] }, event(1, "interaction.resolved", {
      request_id: "perm-1", status: "approved", choice: "allow_session_shell",
    }));
    expect(remembered.timeline?.find((item) => item.id === "perm-1")?.decision).toBe("session");
    const denied = applyEvent({ ...waiting, last_seq: 0, seen: [] }, event(1, "interaction.resolved", {
      request_id: "perm-1", status: "denied", choice: "deny",
    }));
    expect(denied.timeline?.some((item) => item.kind === "approval")).toBe(false);
  });

  it("keeps each step's narration as its own block, in order with tools", () => {
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "fix it" }));
    next = applyEvent(next, event(2, "content.delta", { piece: "Reading first." }));
    next = applyEvent(next, event(3, "tool.planned", { call_id: "a", name: "read" }));
    next = applyEvent(next, event(4, "tool.finished", { call_id: "a", name: "read", ok: true }));
    next = applyEvent(next, event(5, "content.delta", { piece: "Now editing." }));
    next = applyEvent(next, event(6, "tool.planned", { call_id: "b", name: "edit" }));
    next = applyEvent(next, event(7, "tool.finished", { call_id: "b", name: "edit", ok: true }));
    next = applyEvent(next, event(8, "content.delta", { piece: "Do" }));
    next = applyEvent(next, event(9, "content.final", { content: "Done." }));
    next = applyEvent(next, event(10, "turn.completed", {}));
    expect(next.timeline?.map((item) => item.kind === "text" ? `${item.role}:${item.text}` : item.id)).toEqual([
      "user:fix it", "assistant:Reading first.", "a", "assistant:Now editing.", "b", "assistant:Done.",
    ]);
  });

  it("places a failed turn's outcome after that turn only", () => {
    let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "one", run_id: "r1" }));
    next = applyEvent(next, event(2, "turn.failed", { run_id: "r1", error: "Model request failed (HTTP 400): bad" }));
    expect(next.notices).toHaveLength(0);
    next = applyEvent(next, event(3, "turn.started", { prompt: "two" }, "abc:2"));
    next = applyEvent(next, event(4, "content.final", { content: "fine" }, "abc:2"));
    next = applyEvent(next, event(5, "turn.completed", {}, "abc:2"));
    const kinds = next.timeline?.map((item) => item.kind === "status" ? `status:${item.status}:${item.text}` : `${item.role}:${item.text}`);
    expect(kinds).toEqual(["user:one", "status:failed:Model request failed (HTTP 400): bad", "user:two", "assistant:fine"]);
  });
});

it("keeps the stable code of a failure with the turn it ended", () => {
  let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "one", run_id: "r1" }));
  next = applyEvent(next, event(2, "turn.failed", {
    run_id: "r1", error: "HTTP 401", code: "error.key_refused", params: { model: "openai/m" },
  }));
  expect(next.timeline?.at(-1)).toMatchObject({
    kind: "status", text: "HTTP 401", code: "error.key_refused", params: { model: "openai/m" },
  });
});

it("projects explicit execution mode changes and ignores unknown modes", () => {
  const host = applyEvent(state, event(1, "session.policy_updated", { execution_mode: "host" }));
  expect(host.session.execution_mode).toBe("host");
  expect(host.permissions_revision).toBe(1);
  const unknown = applyEvent(host, event(2, "session.policy_updated", { execution_mode: "unknown" }));
  expect(unknown.session.execution_mode).toBe("host");
  expect(applyEvent(unknown, event(3, "session.policy_updated", { execution_mode: "sandbox" })).session.execution_mode).toBe("sandbox");
});

it("calls a turn interrupted, not failed, when the Wright that ran it went away", () => {
  let next = applyEvent({ ...state, timeline: [] }, event(1, "turn.started", { prompt: "one", run_id: "r1" }));
  next = applyEvent(next, event(2, "turn.failed", {
    run_id: "r1", status: "interrupted", error: "stopped", code: "error.session_owner_stopped",
  }));
  expect(next.timeline?.at(-1)).toMatchObject({ kind: "status", status: "interrupted", code: "error.session_owner_stopped" });
});

it("follows a switch to auto review", () => {
  const next = applyEvent(state, event(1, "session.policy_updated", { permission_mode: "auto" }));
  expect(next.session.permission_mode).toBe("auto");
});
