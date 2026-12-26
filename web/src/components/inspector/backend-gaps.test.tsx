import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { parseDiff } from "../code/diff";
import { setLocale } from "../../i18n";
import { applyEvent } from "../../reducer";
import type { EffectivePolicy, Grants, UiEvent, ViewState } from "../../types";
import { InteractionCard } from "../cards/InteractionCard";
import { toolCardFromState, toolCardFromTimeline } from "../cards/ToolCard";
import { Inspector } from "./Inspector";
import { openPanel } from "../../testing/inspectorPanel";

const view = (): ViewState => ({
  stream_id: "stream", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: "session", status: "running", execution: "running", active: true },
  history: [], active_turn: null, plan: {}, pending_interactions: [], notices: [],
  queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null,
    request_prompt_tokens: null, request_completion_tokens: null, request_total_tokens: null,
    context_tokens: null, context_limit: null },
});
const inspector = (state: ViewState) => <Inspector state={state} sessionId="session" open close={() => undefined} />;

beforeEach(() => {
  setLocale("en");
  vi.spyOn(api, "changes").mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
  vi.spyOn(api, "review").mockResolvedValue({ changes: [] });
});
afterEach(() => {
  cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); setLocale("en");
});

describe("backend data in workspace panels", () => {
  it("renders the same structured diff from live and snapshot tool envelopes", () => {
    const data = { file: "file.txt", diff: "--- a/file.txt\n+++ b/file.txt\n@@ -5,2 +7,3 @@\n context\n-old\n+new\n+\n\\ No newline at end of file\n", additions: 2, deletions: 1, diff_truncated: true };
    const state = applyEvent({ ...view(), timeline: [] }, {
      version: 2, stream_id: "stream", event_id: "finished", seq: 1, emitted_at: "now",
      project_id: "p", session_id: "session", type: "tool.finished",
      payload: { call_id: "c", name: "edit", arguments: { file: "file.txt" }, ok: true, data },
    });
    const liveTool = state.timeline!.find((item) => item.call_id === "c")!;
    expect(liveTool.result).toEqual({ ok: true, data });
    // Edits open only while their turn is live; these tests read the diff body.
    const { container, rerender } = render(toolCardFromTimeline(liveTool, undefined, undefined, true));
    expect(container.querySelector(".diff-del .diff-line-old")?.textContent).toBe("6");
    expect(container.querySelector(".diff-add .diff-line-new")?.textContent).toBe("8");
    expect(container.querySelectorAll(".diff-add")).toHaveLength(2);
    expect(screen.getByRole("status").textContent).toContain("64 KiB");
    const liveText = container.textContent;
    rerender(toolCardFromTimeline({ id: "c", kind: "edit", name: "edit", phase: "succeeded", arguments: { file: "file.txt" }, result: { ok: true, data } }, undefined, undefined, true));
    expect(container.textContent).toBe(liveText);
  });

  it("does not mistake changed text beginning with --- or +++ for file headers", () => {
    const parsed = parseDiff("--- a/f\n+++ b/f\n@@ -1 +1,2 @@\n---old\n+++new\n+\n\\ No newline at end of file\n");
    expect([parsed.additions, parsed.deletions]).toEqual([2, 1]);
    expect(parsed.lines.filter((line) => line.type === "add").map((line) => line.newNum)).toEqual([1, 2]);
    expect(parsed.lines.at(-1)?.type).toBe("meta");
    expect(parsed.lines).toHaveLength(7);
  });

  it("renders write diffs from display and does not dump the model payload", () => {
    render(toolCardFromState({
      call_id: "w", name: "write", phase: "succeeded",
      arguments: { file: "tmp/a.py", content: "secret payload" },
      data: { message: "File written", file: "tmp/a.py", chars: 14 },
      display: {
        diff: "--- a/tmp/a.py\n+++ b/tmp/a.py\n@@ -0,0 +1 @@\n+visible\n",
        additions: 1, deletions: 0, diff_truncated: false,
      },
    }, undefined, undefined, true));
    expect(screen.getByText("+1")).toBeTruthy();
    expect(screen.getByText("−0")).toBeTruthy();
    expect(screen.getByText("visible")).toBeTruthy();
    expect(screen.queryByText("File written")).toBeNull();
    expect(screen.queryByText("secret payload")).toBeNull();
  });

  it("prefers display.diff over compact edit data", () => {
    render(toolCardFromState({
      call_id: "e", name: "edit", phase: "succeeded",
      arguments: { file: "a.py" },
      data: { message: "File updated", replacements: 1, additions: 1, deletions: 1 },
      display: { diff: "-old line\n+new line", additions: 1, deletions: 1, diff_truncated: false },
    }, undefined, undefined, true));
    expect(screen.getByText("old line")).toBeTruthy();
    expect(screen.getByText("new line")).toBeTruthy();
    expect(screen.queryByText("File updated")).toBeNull();
  });

  it("renders explicit zero-change diffs and approval audit text", () => {
    render(toolCardFromState({ call_id: "c", name: "edit", phase: "succeeded", data: { diff: "", additions: 0, deletions: 0, diff_truncated: false } }, undefined, undefined, true));
    expect(screen.getByText("No textual diff.")).toBeTruthy();
    render(<InteractionCard sessionId="s" interaction={{ request_id: "permission", kind: "permission", choices: [{ id: "deny", label: "Deny", scope: "invocation", persistence: "none" }] }} respond={async () => true} />);
    // The audit note is the header's tooltip rather than a line on every card.
    expect(document.querySelector(".approval-head")?.getAttribute("title")).toMatch(/Permission requests and decisions are recorded/);
  });

  it("updates elapsed time while live and freezes a history preview", async () => {
    vi.useFakeTimers(); vi.setSystemTime(105_000);
    const state = view();
    state.plan = { observed_at: 105, steps: [{ id: "first", title: "Edit file", status: "in_progress", started_at: 100, ended_at: null, elapsed_ms: 5000, wait_reason: { kind: "permission", request_ids: ["p"] } }] };
    const { rerender } = render(inspector(state));
    expect(screen.getByLabelText("Elapsed 5.0s (including waits)").textContent).toBe("5.0s");
    expect(screen.getByText("Awaiting permission approval")).toBeTruthy();
    await act(async () => { vi.advanceTimersByTime(2000); });
    expect(screen.getByLabelText("Elapsed 7.0s (including waits)").textContent).toBe("7.0s");
    const history = { ...state, session: { ...state.session, active: false, status: "closed", execution: "idle" as const } };
    rerender(inspector(history));
    expect(screen.getByLabelText("Elapsed 5.0s (including waits)").textContent).toBe("5.0s");
    await act(async () => { vi.advanceTimersByTime(10_000); });
    expect(screen.getByLabelText("Elapsed 5.0s (including waits)").textContent).toBe("5.0s");
  });

  it("shows completed time and no elapsed value for an unstarted step", () => {
    const state = view();
    state.plan = { steps: [
      { id: "done", title: "Done", status: "completed", started_at: 100, ended_at: 102, elapsed_ms: 2000 },
      { id: "slow", title: "Slow", status: "completed", started_at: 100, ended_at: 225, elapsed_ms: 125_000 },
      { id: "skipped", title: "Never started", status: "completed", started_at: null, ended_at: 225 },
      { id: "pending", title: "Next", status: "pending", started_at: null, ended_at: null },
    ] };
    const { container } = render(inspector(state));
    const times = [...container.querySelectorAll(".step-time")].map((item) => item.textContent);
    expect(times).toEqual(["2.0s", "2m 05s"]);
    // Duration on the row; the full wording and end time live in its label.
    expect(screen.getByLabelText(/^Elapsed 2\.0s \(including waits\) · Ended /).textContent).toBe("2.0s");
    expect(container.querySelector(".step-card.pending .step-time")).toBeNull();
  });

  it("leaves the status to the icon and expands a long note in place", () => {
    const state = view();
    const long = "Checked every entry point and confirmed nothing was written; the remaining diffs predate this session.";
    state.plan = { steps: [
      { id: "short", title: "Look", status: "completed", note: "Listed the root", started_at: 100, ended_at: 101, elapsed_ms: 1000 },
      { id: "long", title: "Report", status: "completed", note: long, started_at: 101, ended_at: 102, elapsed_ms: 1000 },
      { id: "stuck", title: "Push", status: "blocked", note: "no remote", started_at: null, ended_at: null },
    ] };
    const { container } = render(inspector(state));
    expect(container.querySelector(".step-card.completed")?.textContent).not.toContain("Completed");
    expect(screen.getByText("Listed the root").tagName).toBe("SMALL");
    expect(screen.getByText("Blocked · no remote")).toBeTruthy();
    // Steps not yet done carry their position in the plan.
    expect([...container.querySelectorAll(".step-node")].map((node) => node.textContent)).toEqual(["", "", "3"]);
    const note = screen.getByRole("button", { name: long });
    expect(note.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(note);
    expect(note.getAttribute("aria-expanded")).toBe("true");
    expect(note.className).toContain("expanded");
  });

  it("clears wait details on authoritative updates without changing step state", () => {
    let state = view();
    const event = (seq: number, plan: ViewState["plan"]): UiEvent => ({ version: 2, stream_id: "stream", event_id: `e${seq}`, seq, emitted_at: "now", project_id: "p", session_id: "session", type: "plan.updated", payload: { plan } });
    const step = { id: "first", title: "Edit file", status: "in_progress", started_at: 100, ended_at: null };
    state = applyEvent(state, event(1, { steps: [{ ...step, wait_reason: { kind: "permission", request_ids: ["p"] } }] }));
    const { rerender } = render(inspector(state));
    expect(screen.getByText("Awaiting permission approval")).toBeTruthy();
    state = applyEvent(state, event(2, { steps: [step] }));
    rerender(inspector(state));
    expect(screen.queryByText("Awaiting permission approval")).toBeNull();
    expect(state.plan.steps?.[0].status).toBe("in_progress");
  });

  it("shows policy defaults, conditional overrides and refreshes on policy and reconnect changes", async () => {
    const base = (decision: "allow" | "ask" | "deny") => ({ decision, source: "default", reason_code: "", reason_params: {} });
    const policy: EffectivePolicy = { operation: "file_write", defaults: { in_scope: base("ask"), outside_scope: base("ask") }, directories: ["/project"], read_only: ["/external-ro"], rules: [{ effect: "deny", scope: "project", rule: { tool_name: "edit", pattern: "secrets/*" }, target: "/project/secrets/*", resource_kind: "file", operations: ["file_write"], tool: "edit", description: "edit secrets/*", conditional: true }], constraints: ["protected_permission_files"], precedence: [] };
    const grants: Grants = { version: "test", grants: [], permission_mode: "default", effective_policy: [policy] };
    const request = vi.spyOn(api, "grants").mockResolvedValue(grants);
    const state = view();
    const { rerender } = render(inspector(state));
    openPanel("permissions");
    await waitFor(() => expect(request).toHaveBeenCalled());
    fireEvent.click(await screen.findByText("How each decision is made"));
    expect(await screen.findByText("File write")).toBeTruthy();
    // Project-scoped conditional rules stay in the audit list; global denies are deduped to Always blocked.
    const conditional = screen.getAllByText(/Conditional rule/);
    expect(conditional.length).toBeGreaterThan(0);
    expect(conditional.some((node) => node.textContent?.includes("This project long term"))).toBe(true);
    expect(screen.getByText(/Read-only directory: \/external-ro/)).toBeTruthy();
    expect(screen.getByText("Only through edit")).toBeTruthy();
    expect(screen.getByText("Protected permission files remain blocked.")).toBeTruthy();
    expect(screen.queryByText(/unrestricted/i)).toBeNull();
    request.mockResolvedValue({ ...grants, permission_mode: "bypass", effective_policy: [{ ...policy, defaults: { in_scope: base("allow"), outside_scope: base("allow") } }] });
    const bypass = { ...state, session: { ...state.session, permission_mode: "bypass" } };
    rerender(inspector(bypass));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: "Permission mode" }));
    expect(screen.getByRole("menuitemradio", { checked: true })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
    rerender(inspector({ ...bypass, connection: "reconnecting" }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
    rerender(inspector({ ...bypass, connection: "connected" }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    rerender(inspector({ ...bypass, pending_interactions: [{ request_id: "p", kind: "permission" }] }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(5));
    const committed = applyEvent(bypass, { version: 2, stream_id: "stream", event_id: "policy", seq: 1, emitted_at: "now", project_id: "p", session_id: "session", type: "session.policy_updated", payload: { interaction_mode: "plan", permission_mode: "bypass" } });
    rerender(inspector(committed));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(6));
    expect(committed.session.interaction_mode).toBe("plan");
    expect(committed.permissions_revision).toBe(1);
  });
});
