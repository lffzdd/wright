import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { applyEvent } from "../../reducer";
import type { UiEvent, ViewState } from "../../types";
import { Timeline } from "./Timeline";
import { summarizeTurns, turnKeys } from "./turnSummary";

beforeAll(() => { Element.prototype.scrollTo = vi.fn(); });
afterEach(cleanup);

const fresh = (): ViewState => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: "session", status: "idle", active: true },
  history: [], timeline: [], active_turn: null, plan: {}, pending_interactions: [],
  notices: [], queued_commands: [{ command_id: "c1", prompt: "!git status" }], queue_depth: 1,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null,
    request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
    context_tokens: null, context_limit: null },
});
const emit = (state: ViewState, type: string, payload: Record<string, unknown>): ViewState => {
  const seq = state.last_seq + 1;
  const event: UiEvent = { version: 2, stream_id: "s", seq, event_id: `e${seq}`, emitted_at: "now",
    project_id: "p", session_id: "session", turn_id: "", type, payload };
  return applyEvent(state, event);
};
const started = () => emit(fresh(), "user_command.started", { id: "own_1", command: "git status", command_id: "c1" });
const ended = { id: "own_1", kind: "command", command: "git status", output: "clean", duration_ms: 5, note: "" };

describe("a command the person runs with !", () => {
  it("streams its output, leaves the queue, and ends as one item", () => {
    let state = started();
    expect(state.queue_depth).toBe(0);
    state = emit(state, "user_command.output", { id: "own_1", piece: "cl" });
    state = emit(state, "user_command.output", { id: "own_1", piece: "ean\n" });
    expect(state.timeline).toMatchObject([{ kind: "command", status: "running", output: "clean\n" }]);
    state = emit(state, "user_command.finished", { ...ended, status: "completed", exit_code: 0 });
    expect(state.timeline).toEqual([{ ...ended, status: "completed", exit_code: 0 }]);
    expect(state.files_revision).toBe(state.last_seq);
  });

  it("shows the end of a command whose start this page did not see", () => {
    const state = emit(fresh(), "user_command.finished", { ...ended, status: "completed", exit_code: 0 });
    expect(state.timeline).toHaveLength(1);
  });

  it("shows the command, its output and how it ended", () => {
    const view = render(<Timeline state={started()} />);
    expect(view.getByText("Running…")).toBeTruthy();
    const failed = emit(started(), "user_command.finished", { ...ended, status: "failed", exit_code: 2 });
    view.rerender(<Timeline state={failed} />);
    expect(view.getByText("git status")).toBeTruthy();
    expect(view.getByText("clean")).toBeTruthy();
    expect(view.getByText("Exit code 2")).toBeTruthy();
    const quiet = emit(started(), "user_command.finished", { ...ended, output: "", status: "completed", exit_code: 0 });
    view.rerender(<Timeline state={quiet} />);
    expect(view.getByText("No output")).toBeTruthy();
  });

  it("belongs to no turn, so the turn before it keeps its own summary", () => {
    const items = [
      { id: "u", kind: "text" as const, role: "user", text: "hi" },
      { id: "a", kind: "text" as const, role: "assistant", text: "hello" },
      { ...ended, kind: "command" as const },
    ];
    expect(turnKeys(items)).toEqual(["after:u", "after:u", ""]);
    expect(summarizeTurns(items).size).toBe(1);
  });
});
