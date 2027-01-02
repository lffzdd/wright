import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { applyEvent } from "../../reducer";
import type { UiEvent, ViewState } from "../../types";
import { editMessage } from "../cards/messageEdit";
import { Timeline } from "./Timeline";
import { DiffBody } from "../cards/ToolBodies";
import { toolCardFromTimeline, toolCardFromState } from "../cards/ToolCard";
import { typeMessage } from "../../testing/messageBox";

beforeAll(() => { Element.prototype.scrollTo = vi.fn(); });
afterEach(cleanup);
const fresh = (): ViewState => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: "session", status: "idle", active: true },
  history: [], timeline: [], active_turn: null, plan: {}, pending_interactions: [],
  notices: [], queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null,
    request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
    context_tokens: null, context_limit: null },
});
function emit(state: ViewState, type: string, payload: Record<string, unknown>, turn_id = "turn-1") {
  const seq = state.last_seq + 1;
  const event: UiEvent = { version: 2, stream_id: "s", seq, event_id: `e${seq}`, emitted_at: "now", project_id: "p", session_id: "session", turn_id, type, payload };
  return applyEvent(state, event);
}
const transcript = (state: ViewState) => <Timeline state={state} />;

/** Elements on screen: folded turn steps stay in the page, hidden. */
const shown = (root: Element, selector: string) => [...root.querySelectorAll(selector)].filter((node) => !node.closest("[hidden]"));

describe("subagents in the transcript", () => {
  const spawn = { type: "agent_task", task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1,
    task: "Read the backend routes", status: "running", steps: 0, step_budget: 20, usage: 0, error: "" };
  const running = () => {
    let state = emit(fresh(), "turn.started", { prompt: "Fix it" });
    state = emit(state, "tool.planned", { call_id: "call-spawn", name: "spawn_agent", arguments: { task: spawn.task } });
    state = emit(state, "tool.finished", { call_id: "call-spawn", name: "spawn_agent", ok: true, data: { status: "running" } });
    state = emit(state, "task.updated", spawn);
    state = emit(state, "tool.finished", { call_id: "child-read", name: "read", ok: true, arguments: { file: "routes.py" },
      data: { content: "child bytes" }, agent_depth: 1, agent_task_id: "task-1" });
    return state;
  };

  it("shows the subagent in place of its spawn call, on one row, with what it is doing", () => {
    const { container } = render(transcript(running()));
    const card = container.querySelector(".subagent-card") as HTMLElement;
    expect(container.querySelectorAll('[data-call-id="call-spawn"]')).toHaveLength(1);
    expect(card.parentElement?.dataset.callId).toBe("call-spawn");
    expect(card.textContent).toContain("Read the backend routes");
    expect(card.textContent).toContain("Running");
    // No steps yet, and the budget is not shown: the card says what it is doing instead.
    expect(card.textContent).not.toContain("/20");
    expect(card.textContent).toContain("Read routes.py");
    expect(container.querySelectorAll(".subagent-card")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the backend routes/ }));
    expect(card.querySelector('[data-call-id="child-read"]')).toBeTruthy();
  });

  it("shows the answer from the lifecycle update as soon as the subagent finishes", () => {
    const state = emit(running(), "task.updated", { ...spawn, status: "completed", steps: 2, result: "Routes are fine." });
    const { container } = render(transcript(state));
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Read the backend routes/ }));
    expect(container.querySelector(".subagent-answer")?.textContent).toContain("Routes are fine.");
  });

  it("says why a subagent stopped", () => {
    const state = emit(running(), "task.updated", { ...spawn, status: "cancelled", steps: 17, usage: 513207,
      error: "This turn's shared child-Agent token budget is exhausted" });
    const card = render(transcript(state)).container.querySelector(".subagent-card") as HTMLElement;
    // Stopped is not failed: no red, but the reason is still given.
    expect(card.dataset.status).toBe("stopped");
    expect(card.textContent).toContain("Cancelled");
    expect(card.textContent).toContain("17 steps");
    expect(card.textContent).toContain("token budget is exhausted");
  });

  it("shows a saved session's subagent task and answer", () => {
    const state = fresh();
    state.session.active = false;
    state.timeline = [{ id: "call-spawn", call_id: "call-spawn", kind: "tool", name: "spawn_agent", phase: "succeeded",
      turn_id: "t1", arguments: { task: "Saved task" } }];
    state.subagents = [{ task_id: "task-9", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed",
      task: "Saved task", steps_used: 3, step_budget: 20, total_tokens: 1200, error: "",
      result: "All **three** routes checked." }];
    const { container } = render(transcript(state));
    fireEvent.click(screen.getByRole("button", { name: /Subagent.*Saved task/ }));
    const card = container.querySelector(".subagent-card") as HTMLElement;
    expect(card.textContent).toContain("Completed");
    expect(card.querySelector(".subagent-answer strong")?.textContent).toBe("three");
    expect(card.querySelector(".empty-small")).toBeNull();
  });
});

describe("revealing a subagent", () => {
  it("opens and flashes the subagent row", async () => {
    const state = fresh();
    state.session.active = false;
    state.timeline = [
      { id: "turn-1:user", kind: "text", role: "user", turn_id: "turn-1", text: "Delegate" },
      { id: "call-spawn", call_id: "call-spawn", kind: "tool", name: "spawn_agent", phase: "succeeded",
        turn_id: "turn-1", arguments: { task: "Saved task" } },
      { id: "turn-1:reply", kind: "text", role: "assistant", turn_id: "turn-1", text: "Done" },
    ];
    state.subagents = [{ task_id: "task-9", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed",
      task: "Saved task", steps_used: 3, step_budget: 20, total_tokens: 1200, error: "", result: "Fine." }];
    const { container, rerender } = render(<Timeline state={state} revealCall={null} />);
    rerender(<Timeline state={state} revealCall={{ callId: "call-spawn", agentTaskId: "task-9", request: 1 }} />);
    const target = container.querySelector('[data-agent-task-id="task-9"]') as HTMLElement;
    await waitFor(() => expect(target.querySelector("[data-reveal]")).toBeTruthy());
    // The highlight is styled for this outer element, the same one every tool card has.
    expect(target.classList.contains("tl-indent")).toBe(true);
    expect(target.querySelector(".subagent-card.open")).toBeTruthy();
    expect(container.querySelector(".subagent-answer")?.textContent).toContain("Fine.");
  });
});

describe("real timeline projection", () => {
  it("does not repeat a turn's steps when a turn that took a message midway ends", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Migrate the config" });
    state = emit(state, "tool.planned", { call_id: "c1", name: "read", arguments: { file: "a.txt" } });
    state = emit(state, "tool.finished", { call_id: "c1", name: "read", ok: true });
    const { container, rerender } = render(transcript(state));
    state = emit(state, "turn.interjected", { command_id: "c2", prompt: "Skip B", message_index: 4 });
    rerender(transcript(state));
    state = emit(state, "content.delta", { piece: "Skipping B" });
    rerender(transcript(state));
    // The saved ids replace the live ones, so React has to match the parts by key.
    state = emit(state, "turn.completed", { status: "completed", message_ids: [
      { id: "msg_1", role: "user" }, { id: "msg_2", role: "user" }, { id: "msg_3", role: "assistant" },
    ] });
    rerender(transcript(state));
    expect(container.querySelectorAll(".tool-card")).toHaveLength(1);
    expect(container.textContent?.match(/Skipping B/g)).toHaveLength(1);
  });

  it("shows a message sent mid-turn inside the running turn, marked as added while working", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Migrate the config" });
    state = emit(state, "content.delta", { piece: "Editing A" });
    state = emit(state, "turn.interjected", { command_id: "c2", prompt: "Skip B", message_index: 4 });
    state = emit(state, "content.delta", { piece: "Skipping B" });
    const { container } = render(transcript(state));
    const users = [...container.querySelectorAll(".user-msg")];
    expect(users.map((node) => node.querySelector(".msg-body")?.textContent)).toEqual(["Migrate the config", "Skip B"]);
    expect(users[1].textContent).toContain("Added while working");
    expect(users[0].textContent).not.toContain("Added while working");
    const text = container.querySelector(".timeline")?.textContent ?? "";
    expect(text.indexOf("Editing A")).toBeLessThan(text.indexOf("Skip B"));
    expect(text.indexOf("Skip B")).toBeLessThan(text.indexOf("Skipping B"));
  });

  it("stays pinned when content grows before a programmatic scroll event lands", () => {
    const state = emit(fresh(), "turn.started", { prompt: "Long answer" });
    const { container } = render(transcript(state));
    const scroller = container.querySelector(".conversation-scroll") as HTMLElement;
    const metrics = { top: 0, height: 1000 };
    Object.defineProperty(scroller, "clientHeight", { configurable: true, get: () => 400 });
    Object.defineProperty(scroller, "scrollHeight", { configurable: true, get: () => metrics.height });
    Object.defineProperty(scroller, "scrollTop", { configurable: true, get: () => metrics.top, set: (value: number) => { metrics.top = value; } });

    // Scrolled to the old bottom (600), but the content grew by 50px first.
    metrics.top = 600;
    metrics.height = 1050;
    fireEvent.scroll(scroller);
    expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();

    // A real upward scroll still releases the pin.
    metrics.top = 300;
    fireEvent.scroll(scroller);
    expect(screen.getByRole("button", { name: "Jump to latest" })).toBeTruthy();
  });

  it("mounts the jump control inside composer-inner when given the composer slot", () => {
    const state = emit(fresh(), "turn.started", { prompt: "Long answer" });
    const { container } = render(
      <Timeline state={state}>
        {(jump) => <div className="composer-wrap"><div className="composer-inner">{jump}</div></div>}
      </Timeline>,
    );
    const scroller = container.querySelector(".conversation-scroll") as HTMLElement;
    Object.defineProperty(scroller, "clientHeight", { configurable: true, get: () => 400 });
    Object.defineProperty(scroller, "scrollHeight", { configurable: true, get: () => 1000 });
    Object.defineProperty(scroller, "scrollTop", { configurable: true, get: () => 0, set: () => undefined });
    fireEvent.scroll(scroller);
    expect(container.querySelector(".composer-inner > .jump")).toBeTruthy();
    expect(container.querySelector(".conversation-main-foot > .jump")).toBeNull();
  });

  it("keeps the user prompt, shell arguments and incremental output as tools run", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Run the tests" });
    state = emit(state, "tool.planned", { call_id: "c", name: "shell", arguments: { command: "pytest -q" } });
    state = emit(state, "tool.running", { call_id: "c", name: "shell" });
    state = emit(state, "tool.output", { call_id: "c", output: "Collecting tests\n" });
    state = emit(state, "tool.output", { call_id: "c", output: "Running tests" });
    expect(state.active_turn?.tools[0].phase).toBe("running");
    const { container } = render(transcript(state));
    expect(screen.getByText("Run the tests")).toBeTruthy();
    expect(container.querySelector(".term-cmd")?.textContent).toBe("$ pytest -q");
    expect(screen.getByText(/Collecting tests/).textContent).toContain("Running tests");
  });

  it("shows an answer on the call's own card, at once and after its result", () => {
    let state = emit(fresh(), "turn.started", { prompt: "run tests" });
    const args = { command: "pnpm test src/auth" };
    state = emit(state, "tool.awaiting_approval", { call_id: "c", name: "shell", arguments: args });
    state = emit(state, "interaction.requested", { request_id: "p", call_id: "c", kind: "permission", tool_name: "shell", ...args });
    state = emit(state, "interaction.resolved", { request_id: "p", kind: "permission", status: "approved", choice: "allow_session" });
    const { container, rerender } = render(transcript(state));
    const tag = () => container.querySelector(".tool-card .approval-tag")?.textContent;
    expect(tag()).toBe("Allowed for this session");
    // The command shows once, on its card.
    expect(container.querySelector(".perm-done")).toBeNull();

    state = emit(state, "tool.finished", { call_id: "c", name: "shell", ok: true, data: { returncode: 0, output: "3 passed" },
      permission_audit: { decision: "allow", source: "approval", remembered: true, session_only: true } });
    rerender(transcript(state));
    expect(tag()).toBe("Allowed for this session");
    fireEvent.click(container.querySelector(".tool-card-head")!);
    expect(container.querySelector(".tool-card-body")?.textContent).toContain("3 passed");
  });

  it("keeps a refused call's card, folded, with what it would have run", () => {
    const refuse = (source: string) => emit(emit(fresh(), "turn.started", { prompt: "rm" }), "tool.finished", {
      call_id: "d", name: "shell", ok: false, arguments: { command: "rm a" }, err: "Permission denied: a rule says no",
      data: { permission: { decision: "deny", reason: "a rule says no" } }, permission_audit: { decision: "deny", source },
    });
    const { container, rerender } = render(transcript(refuse("approval")));
    const card = () => container.querySelector(".tool-card")!;
    expect(card().getAttribute("data-status")).toBe("denied");
    expect(card().querySelector(".approval-tag")?.textContent).toBe("Denied");
    expect(card().querySelector(".fail-pill")).toBeNull();
    expect(card().querySelector(".tool-card-body")).toBeNull();
    fireEvent.click(card().querySelector(".tool-card-head")!);
    expect(card().querySelector(".tool-card-body")?.textContent).toBe("You denied this call, so it did not run.commandrm a");

    rerender(transcript(refuse("rule_config")));
    expect(card().querySelector(".approval-tag")?.textContent).toBe("Blocked");
    expect(card().querySelector(".tool-card-body")?.textContent).toContain("Not run: a rule says no");
  });

  it("gives an answer about no call in view a line of its own", () => {
    let state = emit(fresh(), "turn.started", { prompt: "fetch" });
    state = emit(state, "tool.running", { call_id: "c", name: "shell", arguments: { command: "curl example.com" } });
    state = emit(state, "interaction.requested", { request_id: "p", call_id: "c:egress:1", kind: "permission", subject: "example.com" });
    state = emit(state, "interaction.resolved", { request_id: "p", kind: "permission", status: "approved", choice: "allow_once" });
    const { container } = render(transcript(state));
    expect(container.querySelector(".perm-done")?.textContent).toContain("example.com");
    expect(container.querySelector(".approval-tag")).toBeNull();
  });

  it("keeps identical answers in distinct turns in the original summary cards", () => {
    let state = fresh();
    for (const id of ["turn-1", "turn-2"]) {
      state = emit(state, "turn.started", { prompt: `Request ${id}` }, id);
      state = emit(state, "content.delta", { piece: "draft" }, id);
      state = emit(state, "content.final", { content: "## Result\n\n```python\nprint(42)\n```" }, id);
      state = emit(state, "turn.completed", {}, id);
    }
    const { container } = render(transcript(state));
    expect(screen.getAllByText(/print\(42\)/)).toHaveLength(2);
    expect(container.querySelectorAll(".msg-row.assistant-msg")).toHaveLength(2);
    expect(container.querySelectorAll(".reasoning-card")).toHaveLength(0);
    expect(screen.queryByText("draft")).toBeNull();
  });

  it("renders one answer when completion events use a different transport turn id", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Inspect the real page" }, "run-1");
    state = emit(state, "content.final", { content: "Production answer" }, "model-step-1");
    state = emit(state, "turn.completed", {}, "completion-1");
    render(transcript(state));
    expect(screen.getAllByText("Production answer")).toHaveLength(1);
    expect(state.timeline?.filter((item) => item.role === "assistant")).toHaveLength(1);
  });

  it("shows real reasoning separately from the final answer", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Check it" });
    state = emit(state, "reasoning.delta", { piece: "Inspecting the input" });
    state = emit(state, "content.final", { content: "Finished checking" });
    render(transcript(state));
    const reasoning = screen.getByText("Inspecting the input").closest(".reasoning-card");
    expect(reasoning).toBeTruthy();
    fireEvent.click(reasoning!.querySelector("summary")!);
    expect(reasoning?.classList.contains("open")).toBe(true);
    expect(screen.getByText("Finished checking").closest(".msg-card")).toBeTruthy();
    expect(screen.getAllByText("Inspecting the input").length).toBeGreaterThan(0);
  });

  it("animates only items that arrive after the session loaded, once per item", () => {
    const now = vi.spyOn(Date, "now").mockReturnValue(1_000);
    let state = emit(fresh(), "turn.started", { prompt: "First" });
    state = emit(state, "content.final", { content: "Loaded answer" });
    state = emit(state, "turn.completed", {});
    const { container, rerender } = render(transcript(state));
    expect(container.querySelectorAll(".enter")).toHaveLength(0);

    state = emit(state, "turn.started", { prompt: "Second" }, "turn-2");
    state = emit(state, "tool.planned", { call_id: "c2", name: "ls", arguments: { path: "src" } }, "turn-2");
    rerender(transcript(state));
    const live = screen.getByText("List").closest(".tl-indent")!;
    expect(live.classList.contains("enter")).toBe(true);
    expect(screen.getByText("Loaded answer").closest(".enter")).toBeNull();

    // Long after it appeared, the same tool moving into the record must not replay.
    now.mockReturnValue(5_000);
    state = emit(state, "tool.completed", { call_id: "c2", name: "ls", result: { ok: true, data: { entries: [] } } }, "turn-2");
    state = emit(state, "turn.completed", {}, "turn-2");
    rerender(transcript(state));
    expect(screen.getByText("List").closest(".tl-indent")!.classList.contains("enter")).toBe(false);
  });

  it("rises the result row when a turn finishes after the session has loaded", () => {
    const now = vi.spyOn(Date, "now").mockReturnValue(1_000);
    let state = emit(fresh(), "turn.started", { prompt: "First" });
    state = emit(state, "content.final", { content: "Loaded answer" });
    state = emit(state, "turn.completed", {});
    const { container, rerender } = render(transcript(state));
    expect(container.querySelector(".turn-footer-block")?.classList.contains("enter")).toBe(false);

    now.mockReturnValue(2_000);
    state = emit(state, "turn.started", { prompt: "Second" }, "turn-2");
    state = emit(state, "content.final", { content: "Next" }, "turn-2");
    state = emit(state, "turn.completed", {}, "turn-2");
    rerender(transcript(state));
    const feet = [...container.querySelectorAll(".turn-footer-block")];
    expect(feet.map((foot) => foot.classList.contains("enter"))).toEqual([false, true]);
  });

  it("renders replies without a header and marks tool cards open only when expanded", () => {
    let state = emit(fresh(), "turn.started", { prompt: "List it" });
    state = emit(state, "tool.planned", { call_id: "c", name: "ls", arguments: { path: "src" } });
    state = emit(state, "tool.completed", { call_id: "c", name: "ls", result: { ok: true, data: { entries: ["a", "b"] } } });
    state = emit(state, "content.final", { content: "Two files" });
    state = emit(state, "turn.completed", {});
    const { container } = render(transcript(state));
    const reply = screen.getByText("Two files").closest(".msg-card")!;
    expect(reply.querySelector(".msg-card-head")).toBeNull();
    const card = container.querySelector(".tool-card:not(.reasoning-card)")!;
    expect(card.classList.contains("open")).toBe(false);
    fireEvent.click(card.querySelector("button")!);
    expect(card.classList.contains("open")).toBe(true);
  });

  it.each(["turn.completed", "turn.failed", "turn.cancelled"])("keeps ordered reasoning after %s and the next turn", (outcome) => {
    let state = emit(fresh(), "turn.started", { prompt: "Check it" });
    state = emit(state, "reasoning.delta", { piece: "Before " });
    state = emit(state, "reasoning.delta", { piece: "tools" });
    state = emit(state, "content.delta", { piece: "I will inspect" });
    for (const call_id of ["a", "b"]) {
      state = emit(state, "tool.planned", { call_id, name: "read" });
      state = emit(state, "tool.running", { call_id });
      state = emit(state, "tool.finished", { call_id, ok: true });
    }
    state = emit(state, "session.status_changed", { session_id: "session", turn_signal: "model_turn_started" });
    state = emit(state, "reasoning.delta", { piece: "After tools" });
    state = emit(state, "content.delta", { piece: "Final draft" });
    state = emit(state, "content.final", { content: "Final answer" });
    const expected = ["Check it", "Before tools", "I will inspect", "a", "b", "After tools", "Final answer"];
    const order = () => state.timeline?.map((item) => item.text ?? item.call_id);
    expect(order()).toEqual(expected);
    const { container, rerender } = render(transcript(state));
    expect(container.querySelectorAll(".reasoning-card")).toHaveLength(2);
    const first = screen.getByText("Before tools").closest(".reasoning-card")!;
    fireEvent.click(first.querySelector("summary")!);
    state = emit(state, outcome, {});
    rerender(transcript(state));
    // Once settled, the work before the answer folds into one line and the answer stays in view.
    expect(shown(container, ".reasoning-card")).toHaveLength(0);
    expect(screen.getByText("I will inspect").closest("[hidden]")).toBeTruthy();
    expect(screen.getAllByText("Final answer")).toHaveLength(1);
    const fold = screen.getByRole("button", { name: "Expand steps" });
    expect(fold.textContent).toContain("Read 2 files");
    fireEvent.click(fold);
    expect(shown(container, ".reasoning-card")).toHaveLength(2);
    expect(shown(container, ".tool-card").length).toBeGreaterThan(0);
    expect(screen.getByText("I will inspect").closest("[hidden]")).toBeNull();
    // The reasoning opened while the turn ran is still open after folding and unfolding.
    expect(first.classList.contains("open")).toBe(true);
    expect(order()?.slice(0, expected.length)).toEqual(expected);
    // The fold the person opened stays open when the next turn starts.
    state = emit(state, "turn.started", { prompt: "Next" }, "turn-2");
    rerender(transcript(state));
    expect(shown(container, ".reasoning-card")).toHaveLength(2);
  });

  it("continues a snapshot reasoning segment without duplicating it", () => {
    let state: ViewState = {
      ...fresh(),
      active_turn: { turn_id: "turn-1", prompt: "Check", attachments: [], reasoning: "Partial", content: "", tools: [], segment: 1 },
      timeline: [
        { id: "turn-1:user", kind: "text", role: "user", turn_id: "turn-1", text: "Check" },
        { id: "turn-1:reasoning:0", kind: "reasoning", role: "assistant", turn_id: "turn-1", text: "Before" },
        { id: "c", kind: "tool", call_id: "c", name: "read", phase: "succeeded" },
        { id: "turn-1:reasoning:1", kind: "reasoning", role: "assistant", turn_id: "turn-1", text: "Partial" },
      ],
    };
    state = emit(state, "reasoning.delta", { piece: " continued" });
    state = emit(state, "content.final", { content: "Done" });
    state = emit(state, "turn.completed", {});
    const { container } = render(transcript(state));
    expect(container.querySelectorAll(".reasoning-card")).toHaveLength(2);
    expect(screen.getAllByText("Partial continued")).toHaveLength(1);
    // The turn footer also says "Done"; the reply itself appears once.
    expect(screen.getAllByText("Done", { selector: ".msg-body p" })).toHaveLength(1);
  });

  it("separates model retries even without tools", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Check" });
    state = emit(state, "reasoning.delta", { piece: "Attempt one" });
    state = emit(state, "session.status_changed", { session_id: "session", turn_signal: "model_turn_started" });
    state = emit(state, "reasoning.delta", { piece: "Attempt two" });
    expect(state.timeline?.filter((item) => item.kind === "reasoning").map((item) => item.text)).toEqual(["Attempt one", "Attempt two"]);
  });

  it("renders failed snapshot and live tool results with the same error and exit code", () => {
    const result = { ok: false, err: "Process failed", data: { stdout: "failure details", stderr: "problem on stderr", returncode: 2 } };
    const { container, rerender } = render(toolCardFromTimeline({ id: "c", kind: "shell", name: "shell", phase: "failed", arguments: { command: "false" }, result }));
    const snapshotText = container.textContent;
    expect(screen.getByText("exit code 2")).toBeTruthy();
    expect(screen.getByText(/Process failed/).textContent).toContain("problem on stderr");
    let state = emit(fresh(), "turn.started", { prompt: "Check failure" });
    state = emit(state, "tool.planned", { call_id: "c", name: "shell", arguments: { command: "false" } });
    state = emit(state, "tool.finished", { call_id: "c", name: "shell", ...result });
    const liveTool = state.timeline!.find((item) => item.call_id === "c")!;
    expect(liveTool.result).toEqual(result);
    rerender(toolCardFromTimeline(liveTool));
    expect(container.textContent).toBe(snapshotText);
    rerender(toolCardFromState({ call_id: "c", name: "shell", phase: "failed", arguments: { command: "false" }, ...result }));
    expect(container.textContent).toBe(snapshotText);
  });

  it("says nothing on a call nobody was asked about", () => {
    const audit = { decision: "allow", source: "default", reason_code: "permission.read_only_command" };
    const live = { call_id: "c", name: "shell", phase: "succeeded" as const, arguments: { command: "rg foo" },
      ok: true, data: { returncode: 0, output: "" }, permission_audit: audit };
    const { container, rerender } = render(toolCardFromState(live));
    expect(container.querySelector(".approval-tag")).toBeNull();
    rerender(toolCardFromTimeline({ id: "c", kind: "shell", name: "shell", call_id: "c", phase: "succeeded",
      arguments: { command: "rg foo" }, result: { ok: true, data: { returncode: 0 }, permission_audit: audit } } as never));
    expect(container.querySelector(".approval-tag")).toBeNull();
    rerender(toolCardFromState({ ...live, permission_audit: { decision: "allow", source: "approval" } }));
    expect(container.querySelector(".approval-tag")?.textContent).toBe("Allowed");
  });

  it("explains a sandbox denial and grants the directory read-only on request", async () => {
    vi.spyOn(api, "grants").mockResolvedValue({ version: "v1" } as never);
    const addGrant = vi.spyOn(api, "addGrant").mockResolvedValue({} as never);
    const data = { returncode: 1, output: "ls: /outside: Operation not permitted\n", sandbox_denial: { path: "/outside", grant_directory: "/outside", readable: ["/work"], writable: ["/work"] } };
    render(toolCardFromState({ call_id: "c", name: "shell", phase: "failed", arguments: { command: "ls /outside" }, data }, "s"));
    expect(screen.getByRole("status").textContent).toContain("/work");
    fireEvent.click(screen.getByRole("button", { name: /read-only|只读/ }));
    await waitFor(() => expect(addGrant).toHaveBeenCalledWith("s", { kind: "directory", path: "/outside", operations: ["file_read"] }, "session", "v1"));
  });

  it("says that a blocked path holds credentials and opens just that file", async () => {
    vi.spyOn(api, "grants").mockResolvedValue({ version: "v1" } as never);
    const addGrant = vi.spyOn(api, "addGrant").mockResolvedValue({} as never);
    const data = { returncode: 1, output: "cat: /home/me/.npmrc: Operation not permitted\n", sandbox_denial: {
      path: "/home/me/.npmrc", credential: true, reads_openly: true, grant_directory: "", grant_file: "/home/me/.npmrc", grant_write_directory: "", readable: ["/work"], writable: ["/work"] } };
    render(toolCardFromState({ call_id: "c", name: "shell", phase: "failed", arguments: { command: "cat ~/.npmrc" }, data }, "s"));
    expect(screen.getByText(/holds credentials|存放凭据/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /read-only|只读/ }));
    await waitFor(() => expect(addGrant).toHaveBeenCalledWith("s", { kind: "file", path: "/home/me/.npmrc", operations: ["file_read"] }, "session", "v1"));
  });

  it("grants a directory read-write when the sandbox blocked a write", async () => {
    vi.spyOn(api, "grants").mockResolvedValue({ version: "v1" } as never);
    const addGrant = vi.spyOn(api, "addGrant").mockResolvedValue({} as never);
    const data = { returncode: 1, output: "touch: /lib/x: Read-only file system\n", sandbox_denial: { path: "/lib/x", grant_directory: "", grant_write_directory: "/lib", readable: ["/work", "/lib"], writable: ["/work"] } };
    render(toolCardFromState({ call_id: "c", name: "shell", phase: "failed", arguments: { command: "touch /lib/x" }, data }, "s"));
    expect(screen.queryByRole("button", { name: /read-only|只读/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /read and write|可读写/ }));
    await waitFor(() => expect(addGrant).toHaveBeenCalledWith("s", { kind: "directory", path: "/lib", operations: ["file_read", "file_write"] }, "session", "v1"));
    expect(await screen.findByText(/readable and writable|已可读写/)).toBeTruthy();
  });

  it("does not invent diff line numbers or file counts from output lines", () => {
    const { container, rerender } = render(toolCardFromState({ call_id: "c", name: "edit", phase: "succeeded", data: "-old\n+new" }, undefined, undefined, true));
    expect(container.querySelector(".diff-line")?.textContent).toBe("");
    rerender(toolCardFromState({ call_id: "read", name: "read", phase: "succeeded", data: "line one\nline two" }));
    expect(screen.queryByText("2 files")).toBeNull();
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByText(/line one/)).toBeTruthy();
  });

  it("opens write and edit only while running, then folds when done", () => {
    const edit = { call_id: "e", name: "edit", phase: "running", arguments: { file: "a.py" }, data: { diff: "-old\n+new", additions: 1, deletions: 1, diff_truncated: false } } as const;
    const { container, rerender } = render(toolCardFromState(edit, undefined, false, true));
    expect(container.querySelector(".tool-card")!.classList.contains("open")).toBe(true);
    rerender(toolCardFromState({ ...edit, phase: "succeeded" }, undefined, false, false));
    expect(container.querySelector(".tool-card")!.classList.contains("open")).toBe(false);
    fireEvent.click(container.querySelector(".tool-card-head")!);
    expect(container.querySelector(".tool-card")!.classList.contains("open")).toBe(true);
    fireEvent.click(container.querySelector(".tool-card-head")!);
    expect(container.querySelector(".tool-card")!.classList.contains("open")).toBe(false);
  });

  it("keeps an edit without a diff and a denied edit folded", () => {
    const { container, rerender } = render(toolCardFromState({ call_id: "e", name: "edit", phase: "succeeded", arguments: { file: "a.py" } }));
    expect(container.querySelector(".tool-card")!.classList.contains("open")).toBe(false);
    // A denied edit becomes a one-line record with nothing to expand.
    rerender(toolCardFromState({ call_id: "d", name: "edit", phase: "failed", arguments: { file: "a.py" }, data: { diff: "-a\n+b", permission: { decision: "deny" } } }));
    expect(container.querySelector(".tool-card.open")).toBeNull();
    expect(screen.queryByText("+b")).toBeNull();
  });

  it("caps a long diff and shows the rest on request", () => {
    const diff = ["@@ -1,30 +1,30 @@", ...Array.from({ length: 30 }, (_, index) => `+line ${index}`)].join("\n");
    const { container } = render(toolCardFromState({ call_id: "e", name: "edit", phase: "succeeded", arguments: { file: "a.py" }, data: { diff, additions: 30, deletions: 0 } }));
    fireEvent.click(container.querySelector(".tool-card-head")!);
    expect(container.querySelectorAll(".diff-add")).toHaveLength(16);
    fireEvent.click(screen.getByRole("button", { name: "Show 14 more lines" }));
    expect(container.querySelectorAll(".diff-add")).toHaveLength(30);
    expect(screen.queryByRole("button", { name: /more lines/ })).toBeNull();
  });

  it("names a place in a diff only between its parts, and leaves out the empty column of a new file", () => {
    const show = (diff: string) => {
      const { container } = render(<DiffBody text={diff} />);
      return [container.querySelector(".diff-body")!.className, [...container.querySelectorAll(".diff-meta")].map((row) => row.textContent)];
    };
    expect(show("@@ -0,0 +1 @@\n+new")).toEqual(["diff-body no-old", []]);
    expect(show("@@ -1 +0,0 @@\n-gone")).toEqual(["diff-body no-new", []]);
    expect(show("@@ -1 +1 @@\n-a\n+b\n@@ -9 +9 @@\n-c\n+d")).toEqual(["diff-body", ["@@ -9 +9 @@"]]);
  });

  it("does not cap a diff that is only a few rows over", () => {
    const diff = Array.from({ length: 19 }, (_, index) => `+line ${index}`).join("\n");
    const { container } = render(toolCardFromState({ call_id: "e", name: "edit", phase: "succeeded", arguments: { file: "a.py" }, data: { diff } }));
    fireEvent.click(container.querySelector(".tool-card-head")!);
    expect(container.querySelectorAll(".diff-add")).toHaveLength(19);
  });

  it("shows directory entry counts without inventing them for ordinary file reads", () => {
    const { rerender } = render(toolCardFromTimeline({
      id: "dir", kind: "tool", name: "read_directory", phase: "succeeded",
      arguments: { path: "src/middleware/" }, duration_ms: 24,
      result: { output: "auth.ts\nrate-limiter.ts\nsession.ts\ntelemetry.ts\nconfig.ts" },
    }));
    expect(screen.getByText("5 entries")).toBeTruthy();
    expect(screen.getByText("24ms")).toBeTruthy();
    rerender(toolCardFromState({ call_id: "read", name: "read", phase: "succeeded", data: "line one\nline two" }));
    expect(screen.queryByText("2 entries")).toBeNull();
    // The real tool returns structured entries; count those, not JSON lines.
    rerender(toolCardFromTimeline({
      id: "dir2", kind: "tool", name: "ls", phase: "succeeded", arguments: {},
      result: { ok: true, data: { directory: ".", entries: [{ name: "a" }, { name: "src" }], truncated: false } },
    }));
    expect(screen.getByText("2 entries")).toBeTruthy();
  });

  it.each([
    [{ matches: [], incomplete: true, truncated: true }, "The search ran out of time. There may be more matches."],
    [{ matches: [{ path: "a.ts", line: 1, text: "x" }], truncated: true }, "Only the first matches are shown."],
    [{ matches: [] }, "No matches."],
  ])("says when a search did not find everything", (data, note) => {
    let state = emit(fresh(), "turn.started", { prompt: "Look around" });
    state = emit(state, "tool.planned", { call_id: "g", name: "grep", arguments: { pattern: "x" } });
    state = emit(state, "tool.finished", { call_id: "g", ok: true, data });
    const { container } = render(transcript(state));
    if (!screen.queryByText(note)) fireEvent.click(container.querySelector(".tool-card button") as HTMLElement);
    expect(screen.getByText(note)).toBeTruthy();
    expect(screen.queryByText("No matches.") !== null).toBe(note === "No matches.");
  });

  it("keeps a run of steps visible while live and folds it once the turn ends", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Look around" });
    state = emit(state, "reasoning.delta", { piece: "Check the tree" });
    state = emit(state, "tool.planned", { call_id: "d", name: "ls", arguments: { path: "." } });
    state = emit(state, "tool.finished", { call_id: "d", ok: true, data: { entries: [] } });
    state = emit(state, "tool.planned", { call_id: "g", name: "grep", arguments: { pattern: "x" } });
    state = emit(state, "tool.finished", { call_id: "g", ok: true, data: { matches: [] } });
    state = emit(state, "tool.planned", { call_id: "c", name: "shell", arguments: { command: "false" } });
    const { container, rerender } = render(transcript(state));
    // While it runs, the same line says it is working and stays open over the steps.
    const working = screen.getByRole("button", { name: "Collapse steps" });
    expect(working.textContent).toContain("Working");
    expect(screen.getByText("false")).toBeTruthy();
    expect(shown(container, ".tool-card").length).toBeGreaterThanOrEqual(3);

    state = emit(state, "tool.finished", { call_id: "c", ok: false, err: "boom", data: { returncode: 1 } });
    state = emit(state, "content.final", { content: "Done looking" });
    state = emit(state, "turn.completed", {});
    rerender(transcript(state));
    // Settled, the run folds to one line that still says a call failed; opening it shows every step.
    expect(screen.getByText("Done looking")).toBeTruthy();
    expect(shown(container, ".tool-card")).toHaveLength(0);
    const fold = screen.getByRole("button", { name: "Expand steps" });
    expect(fold.textContent).toContain("1 failed");
    fireEvent.click(fold);
    expect(shown(container, ".tool-card").length).toBeGreaterThanOrEqual(3);
  });

  it("shows a short running turn under the working line and leaves it flat once it ends", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Peek" });
    state = emit(state, "tool.planned", { call_id: "r", name: "read", arguments: { path: "a.py" } });
    const { container, rerender } = render(transcript(state));
    expect(screen.getByRole("button", { name: "Collapse steps" }).textContent).toContain("Working");
    // A call that has not ended, or waits for an answer, is not counted as done.
    expect(screen.getByRole("button", { name: "Collapse steps" }).textContent).not.toContain("Read 1 file");
    fireEvent.click(screen.getByRole("button", { name: "Collapse steps" }));
    expect(shown(container, ".tool-card")).toHaveLength(0);

    state = emit(state, "tool.finished", { call_id: "r", ok: true, data: "x" });
    state = emit(state, "content.final", { content: "Seen" });
    rerender(transcript(emit(state, "turn.completed", {})));
    expect(container.querySelector(".process-fold")).toBeNull();
    expect(shown(container, ".tool-card")).toHaveLength(1);
  });

  it("keeps a card opened while a short turn runs open once it ends", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Peek" });
    state = emit(state, "reasoning.delta", { piece: "Look first" });
    state = emit(state, "tool.planned", { call_id: "r", name: "read", arguments: { path: "a.py" } });
    state = emit(state, "tool.finished", { call_id: "r", ok: true, data: "x" });
    const { container, rerender } = render(transcript(state));
    fireEvent.click(container.querySelector(".reasoning-card summary")!);
    expect(container.querySelector(".reasoning-card .reasoning-body")).toBeTruthy();

    state = emit(state, "content.final", { content: "Seen" });
    rerender(transcript(emit(state, "turn.completed", {})));
    expect(container.querySelector(".reasoning-card .reasoning-body")).toBeTruthy();
  });

  it("leaves a short finished turn flat and keeps edits out of a folded one", () => {
    const run = (calls: Array<[string, string]>) => {
      let state = emit(fresh(), "turn.started", { prompt: "Go" });
      for (const [call_id, name] of calls) {
        state = emit(state, "tool.planned", { call_id, name, arguments: { file: "a.py" } });
        state = emit(state, "tool.finished", { call_id, ok: true, data: name === "edit" ? { diff: "-a\n+b" } : "x" });
      }
      state = emit(state, "content.final", { content: "All set" });
      return emit(state, "turn.completed", {});
    };
    const short = render(transcript(run([["r1", "read"], ["r2", "read"]])));
    expect(short.container.querySelector(".process-fold")).toBeNull();
    expect(short.container.querySelectorAll(".tool-card")).toHaveLength(2);
    short.unmount();

    const { container } = render(transcript(run([["r1", "read"], ["r2", "read"], ["e", "edit"], ["r3", "read"], ["r4", "read"]])));
    expect(container.querySelector(".process-fold")).toBeTruthy();
    expect(shown(container, ".tool-card").map((card) => card.getAttribute("data-kind"))).toEqual(["edit"]);
    expect(screen.getByText("All set")).toBeTruthy();
  });

  it("folds settled reasoning to a bulb and its opening words, and shows the full text when opened", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Check it" });
    state = emit(state, "reasoning.delta", { piece: "Read the config first,\nthen compare versions" });
    state = emit(state, "content.final", { content: "Checked" });
    state = emit(state, "turn.completed", {});
    const { container } = render(transcript(state));
    const card = container.querySelector(".reasoning-card")!;
    expect(card.querySelector(".think-ic")).toBeTruthy();
    expect(card.querySelector(".lbl")).toBeNull();
    expect(card.querySelector(".think-preview")?.textContent).toBe("Read the config first, then compare versions");
    expect(card.querySelector(".reasoning-body")).toBeNull();
    fireEvent.click(card.querySelector("summary")!);
    expect(card.querySelector(".think-preview")).toBeNull();
    expect(card.querySelector(".lbl")?.textContent).toBe("Thought");
    expect(card.querySelector(".reasoning-body")?.textContent).toBe("Read the config first,\nthen compare versions");
  });

  it("streams reasoning as a short window pinned to the newest lines", () => {
    let state = emit(fresh(), "turn.started", { prompt: "Check it" });
    state = emit(state, "reasoning.delta", { piece: "Thinking it over" });
    const { container } = render(transcript(state));
    const body = container.querySelector(".reasoning-card.running .reasoning-body");
    expect(body?.classList.contains("tail")).toBe(true);
    expect(container.querySelector(".think-preview")).toBeNull();
  });

  it("shows a lone step without a group around it", () => {
    let state = emit(fresh(), "turn.started", { prompt: "One" });
    state = emit(state, "tool.planned", { call_id: "r", name: "read", arguments: { path: "a.py" } });
    state = emit(state, "tool.finished", { call_id: "r", ok: true, data: { content: "1|x" } });
    state = emit(state, "turn.completed", {});
    const { container } = render(transcript(state));
    expect(container.querySelector(".step-group-head")).toBeNull();
    // The row shows the tool's own name; the card carries its kind for the icon colour.
    expect(screen.getByText("Read")).toBeTruthy();
    expect(container.querySelector(".tool-card")?.getAttribute("data-kind")).toBe("read");
  });

  it("lists each user prompt in the outline and ignores headings inside replies", async () => {
    let state = emit(fresh(), "turn.started", { prompt: "Please design # NotHeading and **NotHeading**" });
    state = emit(state, "tool.planned", { call_id: "c", name: "shell", arguments: { command: "echo '## NotHeading'" } });
    state = emit(state, "tool.output", { call_id: "c", output: "## Output Not Heading\n**Also Not Heading**" });
    state = emit(state, "tool.finished", { call_id: "c", ok: true });

    // One exchange is not a directory yet, even when the reply is full of headings.
    state = emit(state, "content.final", { content: "## Only One Heading\nSome content." });
    state = emit(state, "turn.completed", {});
    const { container, rerender } = render(transcript(state));
    expect(container.querySelector(".timeline-toc-trigger")).toBeNull();

    state = emit(state, "turn.started", { prompt: "More details" }, "turn-2");
    state = emit(state, "content.final", {
      content: "## Overview\nIntro\n\n**Key Takeaways**\n\nDetails\n\n### Implementation\nCode",
    }, "turn-2");
    rerender(transcript(state));

    const trigger = container.querySelector<HTMLButtonElement>(".timeline-toc-trigger");
    expect(trigger).not.toBeNull();
    expect(container.querySelector(".timeline-toc-trigger-count")?.textContent).toBe("2");

    const tagged = container.querySelectorAll("[data-toc-id]");
    expect(tagged.length).toBe(2);
    expect(tagged[0].classList.contains("msg-row")).toBe(true);
    expect(tagged[0].classList.contains("user-msg")).toBe(true);
    expect(tagged[0].querySelector(".avatar")).toBeNull();
    expect(tagged[0].getAttribute("data-toc-id")).toBe("turn-1:user");
    expect(tagged[1].getAttribute("data-toc-id")).toBe("turn-2:user");
    expect(container.querySelector(".markdown-body [data-toc-id]")).toBeNull();

    fireEvent.click(trigger!);
    expect(container.querySelector(".timeline-toc-panel")).not.toBeNull();
    const items = container.querySelectorAll<HTMLButtonElement>(".timeline-toc-item");
    expect(items.length).toBe(2);
    expect(items[0].textContent).toContain("Please design # NotHeading and **NotHeading**");
    expect(items[1].textContent).toContain("More details");
    expect(items[0].textContent).not.toContain("Only One Heading");
    expect(items[1].textContent).not.toContain("Overview");
    expect(items[1].textContent).not.toContain("Key Takeaways");

    const scrollToMock = vi.fn();
    const scroller = container.querySelector(".conversation-scroll") as HTMLElement;
    scroller.scrollTo = scrollToMock;
    vi.spyOn(scroller, "getBoundingClientRect").mockReturnValue({
      top: 50, left: 0, bottom: 500, right: 400, width: 400, height: 450, x: 0, y: 50, toJSON: () => {},
    });
    vi.spyOn(tagged[1], "getBoundingClientRect").mockReturnValue({
      top: 250, left: 0, bottom: 270, right: 300, width: 300, height: 20, x: 0, y: 250, toJSON: () => {},
    });

    fireEvent.click(items[1]);
    expect(scrollToMock).toHaveBeenCalledWith({
      top: 156,
      behavior: "smooth",
    });
    expect(container.querySelector(".timeline-toc-panel")).toBeNull();

    fireEvent.click(container.querySelector<HTMLButtonElement>(".timeline-toc-trigger")!);
    expect(container.querySelector(".timeline-toc-panel")).not.toBeNull();
    expect(container.querySelector(".conversation-scroll-pane > .conversation-outline-host")).toBeTruthy();
    expect(container.querySelector(".conversation-body > .conversation-outline-host")).toBeNull();

    let stateOther = emit(fresh(), "turn.started", { prompt: "Another session" });
    stateOther = { ...stateOther, session: { ...stateOther.session, session_id: "session-other" } };
    stateOther = emit(stateOther, "content.final", { content: "## Solo Heading\nJust one heading." });
    rerender(transcript(stateOther));

    expect(container.querySelector(".timeline-toc-trigger")).toBeNull();
    expect(container.querySelector(".timeline-toc-panel")).toBeNull();
  });
});

describe("projectRelative", () => {
  it("keeps project paths and drops everything outside the project", async () => {
    const { projectRelative } = await import("../inspector/Inspector");
    expect(projectRelative("src/a.ts", "/p")).toBe("src/a.ts");
    expect(projectRelative("/p/src/a.ts", "/p")).toBe("src/a.ts");
    expect(projectRelative("/etc/hosts", "/p")).toBeNull();
    expect(projectRelative("../other/a.ts", "/p")).toBeNull();
    expect(projectRelative("C:\\work\\p\\src\\a.ts", "C:\\work\\p")).toBe("src/a.ts");
    expect(projectRelative("D:\\elsewhere\\a.ts", "C:\\work\\p")).toBeNull();
  });
});

describe("revealing a tool call", () => {
  const folded = (): ViewState => ({
    ...fresh(),
    timeline: [
      { id: "turn-1:user", kind: "text", role: "user", turn_id: "turn-1", text: "Check" },
      { id: "c1", kind: "tool", call_id: "c1", name: "read_file", phase: "succeeded", arguments: { file: "a.py" } },
      { id: "c2", kind: "tool", call_id: "c2", name: "grep", phase: "succeeded", arguments: { pattern: "a" } },
      { id: "turn-1:reply", kind: "text", role: "assistant", turn_id: "turn-1", text: "Done" },
    ],
  });
  const view = (state: ViewState, revealCall: { callId: string; request: number } | null) =>
    <Timeline state={state} revealCall={revealCall} />;

  it("scrolls to the call and highlights it once per request", async () => {
    const state = folded();
    const { container, rerender } = render(view(state, null));
    expect(container.querySelector('[data-call-id="c2"]')).toBeTruthy();
    const scroller = container.querySelector(".conversation-scroll") as HTMLElement;
    // Off screen, further down a long conversation.
    Object.defineProperties(scroller, { clientHeight: { value: 300 }, scrollHeight: { value: 3000 } });
    const card = container.querySelector('[data-call-id="c2"]') as HTMLElement;
    card.getBoundingClientRect = () => ({ top: 900 - scroller.scrollTop }) as DOMRect;
    const scrollTo = vi.fn((options: ScrollToOptions) => { scroller.scrollTop = options.top ?? 0; });
    scroller.scrollTo = scrollTo as unknown as typeof scroller.scrollTo;
    rerender(view(state, { callId: "c2", request: 1 }));
    await waitFor(() => expect(container.querySelector('[data-call-id="c2"] > [data-reveal]')).toBeTruthy());
    expect(scrollTo).toHaveBeenCalledTimes(1);
    expect(scroller.scrollTop).toBe(800);
  });

  it("says so when the call is not in the conversation", async () => {
    const { rerender } = render(view(folded(), null));
    rerender(view(folded(), { callId: "elsewhere", request: 1 }));
    expect(await screen.findByText("That tool call is not in this conversation view.")).toBeTruthy();
  });
});

describe("message actions", () => {
  const settled = (): ViewState => ({
    ...fresh(),
    timeline: [
      { id: "msg_1", kind: "text", role: "user", text: "first", order: 0 },
      { id: "msg_2", kind: "text", role: "assistant", text: "one", order: 1 },
      { id: "msg_3", kind: "text", role: "user", text: "second", order: 2 },
      { id: "call-1", kind: "edit", name: "edit", arguments: { path: "a.ts" }, order: 3 },
      { id: "msg_4", kind: "text", role: "assistant", text: "two", order: 4 },
    ],
  });
  const actions = () => ({ regenerate: vi.fn(), edit: vi.fn(), fork: vi.fn() });

  it("rewrites the message in its own bubble", async () => {
    const restore = vi.fn();
    const open = () => editMessage({
      sessionId: settled().session.session_id, messageId: "msg_3", text: "second", message: "The reply is removed.",
      check: { label: "Restore files", initial: true, onChange: restore },
    });
    const { container } = render(<Timeline state={settled()} messageActions={actions()} />);
    let sent!: Promise<string | null>;
    act(() => { sent = open(); });
    const box = screen.getByRole("textbox", { name: "Edit and resend" });
    expect(container.querySelector(".user-msg.editing")?.contains(box)).toBe(true);
    expect(document.activeElement).toBe(box);
    expect(screen.getByText("The reply is removed.")).toBeDefined();
    fireEvent.click(screen.getByRole("checkbox", { name: "Restore files" }));
    expect(restore).toHaveBeenCalledWith(false);
    typeMessage(box, " ");
    expect(screen.getByRole("button", { name: "Resend" })).toHaveProperty("disabled", true);
    typeMessage(box, "third");
    fireEvent.keyDown(box, { key: "Enter", metaKey: true });
    expect(await sent).toBe("third");
    expect(screen.queryByRole("textbox")).toBeNull();

    act(() => { sent = open(); });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });
    expect(await sent).toBeNull();
    expect(container.querySelector(".user-msg.editing")).toBeNull();
  });

  it("offers edit on the last prompt, regenerate on the last reply, and fork on every reply", () => {
    const handlers = actions();
    render(<Timeline state={settled()} messageActions={handlers} />);

    expect(screen.getAllByRole("button", { name: "Edit and resend" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Regenerate reply" })).toHaveLength(1);
    const forks = screen.getAllByRole("button", { name: "Fork into a new session from here" });
    expect(forks).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Edit and resend" }));
    expect(handlers.edit).toHaveBeenCalledWith("msg_3", "second");
    fireEvent.click(screen.getByRole("button", { name: "Regenerate reply" }));
    expect(handlers.regenerate).toHaveBeenCalledWith("msg_3");
    fireEvent.click(forks[0]);
    expect(handlers.fork).toHaveBeenCalledWith("msg_2");
  });

  it("hides history-changing actions while a turn runs, work is queued, or nothing is wired", () => {
    const running = emit(settled(), "turn.started", { prompt: "third" });
    const queued = { ...settled(), queued_commands: [{ command_id: "q", prompt: "later" }] };
    for (const [state, handlers] of [[running, actions()], [queued, actions()], [settled(), undefined]] as const) {
      render(<Timeline state={state} messageActions={handlers} />);
      expect(screen.queryByRole("button", { name: "Edit and resend" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Regenerate reply" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Fork into a new session from here" })).toBeNull();
      cleanup();
    }
  });

  it("puts a settled turn's reply actions and stats on one footer row", () => {
    const { container } = render(<Timeline state={settled()} messageActions={actions()} />);
    const feet = [...container.querySelectorAll(".turn-footer-block")];
    expect(feet).toHaveLength(2);
    expect(container.querySelectorAll(".assistant-msg .msg-actions")).toHaveLength(0);
    const last = feet[1].querySelector(".turn-foot")!;
    const labels = ["Copy reply as Markdown", "Fork into a new session from here", "Regenerate reply", "View model requests"];
    const buttons = [...last.querySelectorAll(".tf-actions button")];
    expect(buttons.map((button) => button.getAttribute("aria-label"))).toEqual(labels);
    expect(buttons.map((button) => button.getAttribute("data-tip"))).toEqual(labels);
    expect(buttons.every((button) => !button.getAttribute("title"))).toBe(true);
    expect(last.textContent).toContain("Done");
    expect(last.querySelector(".ok")).toBeTruthy();
    expect(container.querySelector(".sum")).toBeNull();
    expect(last.textContent).not.toContain("tool call");
    expect(last.textContent).not.toContain("rounds");
    expect(last.querySelector(".warn")).toBeNull();
    expect(feet.map((foot) => foot.classList.contains("latest"))).toEqual([false, true]);
  });

  it("shows original Loom duration, tokens, and the file summary card", () => {
    const onViewChanges = vi.fn();
    const state = settled();
    state.timeline = [
      { id: "msg_1", kind: "text", role: "user", text: "first", order: 0 },
      { id: "msg_2", kind: "text", role: "assistant", text: "one", order: 1, turn_elapsed_ms: 94_000, model_turns: 9,
        turn_usage: { input_tokens: 48210, output_tokens: 6120, cost_usd: 0.92 } },
      { id: "msg_3", kind: "text", role: "user", text: "second", order: 2 },
      { id: "call-1", kind: "edit", name: "edit", phase: "succeeded", arguments: { path: "a.ts" },
        result: { display: { additions: 1, deletions: 0 } }, order: 3 },
      { id: "msg_4", kind: "text", role: "assistant", text: "two", order: 4,
        turn_elapsed_ms: 21_000, model_turns: 2, turn_usage: { input_tokens: 21000, output_tokens: 3900 } },
    ];
    render(<Timeline state={state} messageActions={actions()} onViewChanges={onViewChanges} />);
    const feet = document.querySelectorAll(".turn-foot");
    const first = feet[0];
    const last = feet[1];
    expect(first.textContent).toContain("9 rounds");
    expect(first.textContent).toContain("$0.92");
    expect([...first.querySelectorAll(".tf-meta")].map((node) => node.textContent)).toEqual(["·", "9 rounds", "·", "$0.92"]);
    expect(last.textContent).toContain("Done");
    expect(last.textContent).toContain("21s");
    expect(last.textContent).toContain("24.9K tokens");
    expect(last.textContent).toContain("2 rounds");
    expect(last.textContent).not.toContain("$");
    expect(last.textContent).not.toContain("Elapsed");
    expect(last.textContent).not.toContain("Input");
    expect(document.querySelector(".sum.sum-one .sum-single")?.textContent).toContain("Modified");
    expect(document.querySelector(".sum.sum-one .sum-path")?.textContent).toBe("a.ts");
    expect(document.querySelectorAll(".sum.sum-one .sum-row")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "View changes" }));
    expect(onViewChanges).toHaveBeenCalled();
  });

  it("shows how much of a turn's input was cached, and flags a large input the cache barely served", () => {
    const state = settled();
    state.timeline = [
      { id: "msg_1", kind: "text", role: "user", text: "first", order: 0 },
      { id: "msg_2", kind: "text", role: "assistant", text: "one", order: 1, model_turns: 4,
        turn_usage: { input_tokens: 40000, output_tokens: 900, cache_read_tokens: 35600 } },
      { id: "msg_3", kind: "text", role: "user", text: "second", order: 2 },
      { id: "msg_4", kind: "text", role: "assistant", text: "two", order: 3, model_turns: 9,
        turn_usage: { input_tokens: 200000, output_tokens: 3000, cache_read_tokens: 8000 } },
    ];
    render(<Timeline state={state} messageActions={actions()} />);
    const [good, bad] = [...document.querySelectorAll(".turn-foot .cache-rate")];
    expect(good.textContent).toBe("89% cached");
    expect(good.hasAttribute("data-low")).toBe(false);
    expect(bad.textContent).toBe("4% cached");
    expect(bad.hasAttribute("data-low")).toBe(true);
  });

  it("names a cancelled turn in the footer", () => {
    const state = settled();
    state.timeline = [...state.timeline!, { id: "s1", kind: "status", status: "cancelled", order: 5 }];
    const { container } = render(<Timeline state={state} />);
    expect(container.querySelectorAll(".turn-foot .warn")).toHaveLength(1);
    expect(container.querySelectorAll(".turn-outcome")).toHaveLength(0);
  });

  it("tells a failure once, in its card, and keeps the figures below", () => {
    const state = settled();
    state.timeline = [
      ...state.timeline!.map((item) => item.id === "msg_4" ? { ...item, turn_usage: { input_tokens: 120, output_tokens: 30 } } : item),
      { id: "s1", kind: "status", status: "failed", order: 5 },
    ];
    const { container } = render(<Timeline state={state} />);
    expect(container.querySelectorAll(".turn-outcome.failed")).toHaveLength(1);
    expect(container.querySelectorAll(".turn-foot .warn")).toHaveLength(0);
    expect([...container.querySelectorAll(".turn-foot")].at(-1)?.textContent).toContain("150");
  });

  it("offers to try a failed turn again, and nothing of the kind while it cannot be", () => {
    const state = { ...settled(), timeline: [...(settled().timeline ?? []).slice(0, 3),
      { id: "s1", kind: "status", status: "failed", text: "no network", order: 5 }] } as ViewState;
    const offered = actions();
    const { rerender } = render(<Timeline state={state} messageActions={offered} />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(offered.regenerate).toHaveBeenCalledOnce();
    rerender(<Timeline state={state} />);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("does not offer regenerate when the last prompt has no reply yet", () => {
    const state = { ...settled(), timeline: (settled().timeline ?? []).slice(0, 3) };
    render(<Timeline state={state} messageActions={actions()} />);
    expect(screen.queryByRole("button", { name: "Regenerate reply" })).toBeNull();
    expect(screen.getByRole("button", { name: "Edit and resend" })).toBeDefined();
  });
});

it("says whom a queued turn waits for, by code when there is one", () => {
  const queued = (payload: Record<string, unknown>) => emit(fresh(), "session.status_changed", {
    session_id: "session", execution: "queued", queue_reason: "raw reason", ...payload,
  });
  const open = vi.fn();
  const behind = (needsYou: boolean) => ({ title: "Tidy the page", needsYou, open });
  const { container, rerender } = render(transcript(queued({
    queue_code: "queue.session_elsewhere", queue_name: "other", queue_pid: "12",
  })));
  const line = () => container.querySelector(".queue-reason")?.textContent;
  expect(line()).toContain("“other” in another Wright (process 12) is working in this directory");
  rerender(<Timeline state={queued({ queue_code: "queue.session", queue_name: "2f8de6" })} queuedBehind={behind(false)} />);
  expect(line()).toContain("“Tidy the page” is working in this directory");
  rerender(<Timeline state={queued({ queue_code: "queue.session", queue_name: "2f8de6" })} queuedBehind={behind(true)} />);
  expect(line()).toContain("“Tidy the page” has this directory and needs an answer from you");
  fireEvent.click(screen.getByRole("button", { name: "Go there" }));
  expect(open).toHaveBeenCalledOnce();
  expect(container.textContent).not.toContain("No execution yet");
  rerender(transcript(queued({})));
  expect(line()).toContain("raw reason");
});

it("marks a turn that Wright's exit cut off in the plain history", () => {
  const state = { ...fresh(), timeline: undefined, history: [
    { turn_id: "t", status: "interrupted", user: "go", assistant: "half of" },
  ] } as unknown as ViewState;
  const { container } = render(transcript(state));
  expect(container.textContent).toContain("This turn was interrupted when Wright stopped.");
  expect(container.textContent).toContain("half of");
});

it("says once that Wright's exit cut the turn off, and offers to go on", () => {
  let state = emit(fresh(), "turn.started", { prompt: "go" });
  state = emit(state, "tool.planned", { call_id: "c", name: "shell", arguments: { command: "make" } });
  state = emit(state, "tool.finished", { call_id: "c", ok: true, data: { returncode: 0 } });
  state = emit(state, "turn.failed", { status: "interrupted", error: "Wright stopped before this run finished" });
  const suggest = vi.fn();
  const { container } = render(<Timeline state={state} onSuggest={suggest} />);
  expect(screen.getAllByText("This turn was interrupted when Wright stopped.")).toHaveLength(1);
  expect(container.textContent).not.toContain("failed");
  expect(container.textContent).not.toContain("before this run finished");
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(suggest).toHaveBeenCalledWith("Continue");
});

it("shows only the latest retry while it waits, and none once the turn has failed", () => {
  const retry = (attempt: number) => ({ code: "notice.model_retry", text: `Retry ${attempt}`,
    params: { detail: "HTTP 500", seconds: "2", attempt: String(attempt), attempts: "5" } });
  let state = emit(fresh(), "turn.started", { prompt: "Go" });
  state = emit(state, "system.notice", retry(2));
  state = emit(state, "system.notice", retry(3));
  const { container, rerender } = render(transcript(state));
  const lines = () => [...container.querySelectorAll(".system-notice")].map((line) => line.textContent);
  expect(lines()).toHaveLength(1);
  expect(lines()[0]).toContain("attempt 3 of 5");
  const failed: ViewState = { ...state, active_turn: null, session: { ...state.session, execution: "idle", status: "idle" },
    timeline: [...state.timeline!, { id: "s1", kind: "status", status: "failed", text: "no luck", turn_id: "turn-1", order: 9 }] };
  rerender(transcript(failed));
  expect(lines()).toEqual([]);
});

it("leads from a refused key to the model settings, and not from other failures", () => {
  const failed = (code: string): ViewState => ({ ...fresh(), timeline: [
    { id: "msg_1", kind: "text", role: "user", text: "Go", turn_id: "turn-1", order: 1 },
    { id: "s1", kind: "status", status: "failed", code, params: {}, text: "no", turn_id: "turn-1", order: 2 },
  ] } as ViewState);
  const modelSettings = vi.fn();
  const offered = { regenerate: vi.fn(), edit: vi.fn(), fork: vi.fn(), modelSettings };
  const { rerender } = render(<Timeline state={failed("error.key_refused")} messageActions={offered} />);
  fireEvent.click(screen.getByRole("button", { name: "Model settings" }));
  expect(modelSettings).toHaveBeenCalledOnce();
  rerender(<Timeline state={failed("error.model_server")} messageActions={offered} />);
  expect(screen.queryByRole("button", { name: "Model settings" })).toBeNull();
});

it("answers /status with one card, the latest", () => {
  const status = (total: string) => ({ code: "notice.status", text: "Session: s1",
    params: { session: "s1", directory: "/work/shop", sent: "900", received: "100", total } });
  let state = emit(fresh(), "system.notice", status("1000"));
  state = emit(state, "system.notice", status("2000"));
  const { container } = render(transcript(state));
  expect(screen.getAllByRole("region", { name: "Session status" })).toHaveLength(1);
  expect(screen.getByText("/work/shop")).toBeTruthy();
  expect(container.textContent).toContain("2K tokens");
  expect(container.querySelector(".system-notice")).toBeNull();
});
