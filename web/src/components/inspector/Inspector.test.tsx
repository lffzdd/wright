import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import type { ViewState } from "../../types";
import { Inspector } from "./Inspector";
import { openPanel, shownPanel } from "../../testing/inspectorPanel";

const view = (sessionId = "a", active = true): ViewState => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: sessionId, status: "idle", active, execution_root: "/project" },
  history: [], active_turn: null, plan: {}, pending_interactions: [], notices: [], queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null, request_prompt_tokens: null,
    request_completion_tokens: null, request_total_tokens: null, context_tokens: null, context_limit: null },
});
const inspector = (state: ViewState) => <Inspector state={state} sessionId={state.session.session_id} open
  close={() => undefined} />;
const tabNames = () => [...document.querySelectorAll(".panel-tab-label")].map((item) => item.textContent);
const deferred = <T,>() => {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
};
const patch = (text: string) => ({ path: "a.txt", patch: `--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+${text}\n`, truncated: false, binary: false });
const pickChangeScope = (value: "git" | "session") => {
  const label = value === "session" ? "This session" : "Uncommitted";
  fireEvent.click(screen.getByRole("radio", { name: label }));
};

beforeEach(() => {
  setLocale("en");
  localStorage.clear();
  vi.spyOn(api, "changes").mockImplementation(async (_id, scope) => ({ changes: scope === "staged" ? [] : [{ path: "a.txt", status: "M" }], baseline: "HEAD", local_warning: false }));
  vi.spyOn(api, "review").mockResolvedValue({ changes: [] });
  vi.spyOn(api, "tree").mockResolvedValue({ path: "", entries: [] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); setLocale("en"); });

describe("Inspector task tab", () => {
  it("keeps the goal, the changes, the files and one hint while nothing has happened", () => {
    render(inspector(view()));
    expect(screen.getByText("No goal set yet.").closest(".goal-card")).toBeTruthy();
    expect([...document.querySelectorAll("#inspector-panel-task .activity-card h3")].map((item) => item.textContent))
      .toEqual(["Changes", "Files", "Context", "Permissions"]);
    expect(document.querySelector("#inspector-panel-task .inspector-task-empty")).toBeTruthy();
    for (const text of ["No active plan for this turn.", "No files accessed in this session.", "No subagents"]) {
      expect(screen.queryByText(text)).toBeNull();
    }
  });

  it("shows the goal in its own card and what the plan is for above its steps", () => {
    const state = view();
    const step = { id: "1", title: "Look around", status: "pending", started_at: null, ended_at: null };
    const plan = { ...state.plan, objective: "Fix the total", steps: [step] } as typeof state.plan;
    const goal = { id: "g", objective: "All tests pass", status: "active", code: "", reason: "", judging: false,
      resume_at: null, max_turns: 9, max_tokens: null, turns: 2, tokens: 1500, seconds: 61 } as const;
    render(inspector({ ...state, plan, session: { ...state.session, user_goal: "Title", goal } }));
    const card = screen.getByText("All tests pass").closest(".goal-card")!;
    expect(card.textContent).toContain("Working toward the goal 2 of 9 turns · 1m 01s · 1.5K tokens");
    expect(screen.getByText("Fix the total").closest(".inspector-plan")).toBeTruthy();
  });

  it("shows the title of the session when no goal is set", () => {
    const state = view();
    render(inspector({ ...state, session: { ...state.session, user_goal: "Ship the redesign" } }));
    expect(screen.getByText("Ship the redesign").closest(".goal-card")).toBeTruthy();
    expect(screen.queryByText("No goal set yet.")).toBeNull();
  });
});

describe("Inspector subagent list", () => {
  it("lists subagents with live progress and opens a subagent's details, which lead to its row in the conversation", () => {
    const state = view();
    state.subagents = [{ task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "running",
      task: "Read the backend routes", steps_used: 0, step_budget: 20, total_tokens: 0, error: "" }];
    // Live progress wins over the snapshot, as in the conversation's card.
    state.agents = [{ task_id: "task-1", depth: 1, content: "", tools: [], status: "completed", steps: 3,
      step_budget: 20, total_tokens: 12000, tool_call_id: "call-spawn", task: "Read the backend routes" }];
    const showMessage = vi.fn();
    render(<Inspector state={state} sessionId="a" open close={() => undefined} showMessage={showMessage} />);
    const row = screen.getByRole("button", { name: /Read the backend routes/ });
    expect(row.closest<HTMLElement>("[data-tone]")!.dataset.tone).toBe("ok");
    expect(row.textContent).toContain("3 steps");
    expect(row.title).toContain("Completed · 3 steps · 12K tokens");
    fireEvent.click(row);
    fireEvent.click(screen.getByRole("button", { name: "Show in conversation" }));
    expect(showMessage).toHaveBeenCalledWith({ callId: "call-spawn", agentTaskId: "task-1" });
  });
});

describe("Inspector subagent cache share", () => {
  it("shows how much of a subagent's input was cached, live and from a saved session", () => {
    const state = view();
    state.subagents = [{ task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed",
      task: "Saved", total_tokens: 52000, prompt_tokens: 50000, cache_read_tokens: 45000, error: "" }];
    state.agents = [{ task_id: "task-2", depth: 1, content: "", tools: [], status: "running", total_tokens: 21000,
      prompt_tokens: 20000, cache_read_tokens: 2000, tool_call_id: "call-live", task: "Live" }];
    render(<Inspector state={state} sessionId="a" open close={() => undefined} showMessage={vi.fn()} />);
    expect(screen.getByRole("button", { name: /Saved/ }).title).toContain("90% cached");
    expect(screen.getByRole("button", { name: /Live/ }).title).toContain("10% cached");
  });
});

describe("Inspector nested subagent", () => {
  it("goes back through its parent, and shows the row of the one the session started", () => {
    const state = view();
    state.subagents = [
      { task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed", task: "Top" },
      { task_id: "task-2", parent_id: "task-1", tool_call_id: "child-spawn", depth: 2, status: "completed", task: "Nested" },
    ];
    const showMessage = vi.fn();
    render(<Inspector state={state} sessionId="a" open close={() => undefined} showMessage={showMessage} />);
    fireEvent.click(screen.getByRole("button", { name: /Nested/ }));
    fireEvent.click(screen.getByRole("button", { name: "Show in conversation" }));
    expect(showMessage).toHaveBeenCalledWith({ callId: "call-spawn", agentTaskId: "task-1" });
    fireEvent.click(screen.getByRole("button", { name: "Top" }));
    expect(screen.getByRole("heading", { name: "Top" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    expect(screen.getByRole("region", { name: "Subagents" })).toBeTruthy();
  });
});

describe("Inspector cards", () => {
  it("opens each panel from its card, and goes back to the cards", () => {
    const state = view(); state.accessed_files = [{ path: "a.ts", access: "read" }];
    render(inspector(state));
    fireEvent.click(screen.getByRole("button", { name: /^Files\s*1 used in this session$/ }));
    expect(shownPanel()).toBe("Files");
    fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
    expect(shownPanel()).toBe("Overview");
    fireEvent.click(screen.getByRole("button", { name: /^Permissions/ }));
    expect(shownPanel()).toBe("Permissions");
    // Both stay open beside the overview, and the last one closed gives way to the one before it.
    expect(tabNames()).toEqual(["Overview", "Files", "Permissions"]);
    fireEvent.click(screen.getByRole("button", { name: "Close Permissions" }));
    expect(tabNames()).toEqual(["Overview", "Files"]);
    expect(shownPanel()).toBe("Overview");
    expect(screen.queryByRole("button", { name: "Close Overview" })).toBeNull();
  });

  it("opens panels from the plus as well, and finds them again after a reload", () => {
    const { unmount } = render(inspector(view()));
    for (const name of ["Changes", "Context"]) {
      fireEvent.click(screen.getByRole("button", { name: "Open in a tab" }));
      fireEvent.click(screen.getByRole("menuitem", { name }));
    }
    expect(tabNames()).toEqual(["Overview", "Changes", "Context"]);
    unmount();
    const again = render(inspector(view()));
    expect(tabNames()).toEqual(["Overview", "Changes", "Context"]);
    expect(shownPanel()).toBe("Context");
    again.unmount();
    render(inspector(view("other")));
    expect(tabNames()).toEqual(["Overview"]);
  });

  it("names the changed files and opens the one that is chosen", async () => {
    vi.mocked(api.changes).mockImplementation(async (_id, scope) => ({ baseline: "HEAD", local_warning: false,
      changes: scope === "staged" ? [] : Array.from({ length: 8 }, (_, index) => (
        { path: `src/f${index}.ts`, status: "M", additions: 2, deletions: 1 })) }));
    vi.spyOn(api, "patch").mockResolvedValue(patch("chosen"));
    render(<Inspector state={view()} sessionId="a" open uncommitted={8} close={() => undefined} />);
    const card = screen.getByRole("region", { name: "Changes" });
    expect(await within(card).findByText("+16")).toBeTruthy();
    expect(card.querySelectorAll(".card-file")).toHaveLength(7);
    expect(within(card).getByRole("button", { name: "2 more" })).toBeTruthy();
    fireEvent.click(within(card).getByTitle("src/f1.ts"));
    expect(shownPanel()).toBe("Changes");
    expect(await screen.findByRole("button", { name: /M src\/f1.ts/, pressed: true })).toBeTruthy();
    expect(screen.getAllByRole("button", { pressed: true })).toHaveLength(1);
  });

  it("is where it was left after it was closed", () => {
    const at = (open: boolean) => <Inspector state={view()} sessionId="a" open={open} close={() => undefined} />;
    const { rerender } = render(at(true));
    openPanel("files");
    rerender(at(false));
    rerender(at(true));
    expect(shownPanel()).toBe("Files");
  });

  it("does not read the changes while it is closed", () => {
    render(<Inspector state={view()} sessionId="a" open={false} close={() => undefined} />);
    expect(api.changes).not.toHaveBeenCalled();
  });

  it("switches to a panel another part of the window asks for", () => {
    const { rerender } = render(<Inspector state={view()} sessionId="a" open close={() => undefined} />);
    rerender(<Inspector state={view()} sessionId="a" open tabRequest={{ tab: "context", request: 1 }} close={() => undefined} />);
    expect(shownPanel()).toBe("Context");
  });
});

describe("Inspector request and content state", () => {
  it("keeps the selected patch request alive while changes refresh", async () => {
    const pending = deferred<Awaited<ReturnType<typeof api.patch>>>();
    vi.spyOn(api, "patch").mockReturnValue(pending.promise);
    const state = view();
    const { rerender } = render(inspector(state));
    openPanel("changes");
    fireEvent.click(await screen.findByRole("button", { name: /M\s*a.txt/ }));
    rerender(inspector({ ...state, session: { ...state.session, status: "running" } }));
    await act(async () => { pending.resolve(patch("selected patch")); });
    expect(await screen.findByText("selected patch")).toBeTruthy();
  });

  it("keeps task review separate from the working tree", async () => {
    vi.mocked(api.changes).mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
    vi.mocked(api.review).mockResolvedValue({ changes: [{ path: "a.txt", state: "task", origin: "task", can_revert: true }], revision: "session-r1" });
    render(inspector(view()));
    openPanel("changes");
    expect(await screen.findByText("No uncommitted changes.")).toBeTruthy();
    expect(api.review).not.toHaveBeenCalled();
    pickChangeScope("session");
    expect(await screen.findByRole("button", { name: /M\s*a.txt/ })).toBeTruthy();
    expect(screen.queryByText("No uncommitted changes.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Accept review" })).toBeNull();
  });

  it("keeps the Changes panel and its scope when switching away and back", async () => {
    vi.mocked(api.changes).mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
    render(inspector(view()));
    openPanel("changes");
    expect(await screen.findByText("No uncommitted changes.")).toBeTruthy();
    pickChangeScope("session");
    openPanel("task");
    expect((document.getElementById("inspector-panel-changes") as HTMLElement).hidden).toBe(true);
    const fetches = vi.mocked(api.changes).mock.calls.length;
    openPanel("changes");
    expect(screen.getByRole("radio", { name: "This session" }).getAttribute("aria-checked")).toBe("true");
    expect(vi.mocked(api.changes).mock.calls.length).toBe(fetches);
  });

  it("shows one tab at a time, or several in groups of their own", async () => {
    render(inspector(view()));
    const files = () => document.getElementById("inspector-panel-files") as HTMLElement;
    const changes = () => document.getElementById("inspector-panel-changes") as HTMLElement;
    const strips = () => [...document.querySelectorAll(".inspector-head")].map((head) => (
      [...head.querySelectorAll(".panel-tab-label")].map((label) => label.textContent)));
    openPanel("files");
    openPanel("changes");
    expect(changes().hidden).toBe(false);
    expect(files().hidden).toBe(true);
    expect(screen.queryByRole("separator", { name: "Resize split panes" })).toBeNull();

    // The files were looked at last before the changes, so they come back in their place.
    openPanel("files");
    openPanel("changes");
    const before = changes();
    fireEvent.contextMenu(screen.getByRole("tab", { name: "Changes" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Split down" }));
    expect(strips()).toEqual([["Overview", "Files"], ["Changes"]]);
    expect(files().hidden).toBe(false);
    expect(changes()).toBe(before);
    expect([changes().style.left, changes().style.width]).toEqual(["0%", "100%"]);
    const bar = screen.getByRole("separator", { name: "Resize split panes" });
    fireEvent.keyDown(bar, { key: "ArrowDown" });
    expect(bar.getAttribute("aria-valuenow")).toBe("55");
    // One way out of the panel, at the top right.
    expect(screen.getAllByRole("button", { name: "Close inspector" })).toHaveLength(1);

    // What is opened goes to the group last used.
    fireEvent.pointerDown(files());
    openPanel("context");
    expect(strips()).toEqual([["Overview", "Files", "Context"], ["Changes"]]);
    expect(changes().hidden).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Close Changes" }));
    expect(strips()).toEqual([["Overview", "Files", "Context"]]);
    expect(screen.queryByRole("separator", { name: "Resize split panes" })).toBeNull();
  });

  it("keeps a file in a tab of its own on a double click, while single clicks replace one another", async () => {
    vi.mocked(api.tree).mockResolvedValue({ path: "", entries: ["a.txt", "b.txt"].map((name) => (
      { path: name, name, kind: "file" as const, size: 1 })) });
    vi.spyOn(api, "file").mockImplementation(async (_id, path) => ({ path, content: `text of ${path}`, binary: false }));
    render(inspector(view()));
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.txt/ }));
    fireEvent.click(screen.getByRole("treeitem", { name: /b.txt/ }));
    expect(tabNames()).toEqual(["Overview", "b.txt"]);
    expect(await screen.findByText("text of b.txt")).toBeTruthy();

    fireEvent.doubleClick(screen.getByRole("treeitem", { name: /b.txt/ }));
    expect(tabNames()).toEqual(["Overview", "Files", "b.txt"]);
    expect(shownPanel()).toBe("b.txt");
    openPanel("files");
    fireEvent.click(screen.getByRole("treeitem", { name: /a.txt/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Keep in its own tab" }));
    expect(tabNames()).toEqual(["Overview", "Files", "b.txt", "a.txt"]);
    expect(await screen.findByText("text of a.txt")).toBeTruthy();
  });

  it("keeps the scope explanation in a tooltip and a screen-reader description", async () => {
    vi.mocked(api.changes).mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
    render(inspector(view()));
    openPanel("changes");
    const scope = await screen.findByLabelText("Change scope");
    const help = document.getElementById(scope.getAttribute("aria-describedby") ?? "");
    expect(help?.textContent).toMatch(/not committed/);
    expect(help?.classList.contains("sr-only")).toBe(true);
    expect(document.querySelector(".changes-scope-info")?.getAttribute("title")).toBe(help?.textContent);
  });

  it("only enables session undo when the server says it is safe", async () => {
    vi.mocked(api.review).mockResolvedValue({ changes: [{ path: "a.txt", state: "conflict", origin: "task", can_revert: false }], revision: "session-r1" });
    render(inspector(view()));
    openPanel("changes");
    pickChangeScope("session");
    const undo = await screen.findByRole("button", { name: /Undo \d+ available changes/ }) as HTMLButtonElement;
    expect(undo.disabled).toBe(true);
  });

  it("does not show a directory as empty while loading or after a failed request", async () => {
    const pending = deferred<Awaited<ReturnType<typeof api.tree>>>();
    vi.mocked(api.tree).mockReturnValue(pending.promise);
    const { rerender } = render(inspector(view()));
    openPanel("files");
    // The project tree loads as soon as the tab opens; no extra click.
    expect(screen.getByRole("status").textContent).toBe("Loading…");
    expect(screen.queryByText("This directory is empty.")).toBeNull();
    await act(async () => { pending.resolve({ path: "", entries: [] }); });
    expect(await screen.findByText("This directory is empty.")).toBeTruthy();
    vi.mocked(api.tree).mockRejectedValue(new Error("directory unavailable"));
    rerender(inspector(view("b")));
    expect((await screen.findByRole("alert")).textContent).toContain("directory unavailable");
    expect(screen.queryByText("This directory is empty.")).toBeNull();
  });

  it("normalizes absolute accessed paths for file reads and displays an empty file", async () => {
    const file = vi.spyOn(api, "file").mockResolvedValue({ path: "src/empty.ts", content: "", binary: false });
    vi.mocked(api.tree).mockImplementation(async (_id, path = "") => {
      if (path === "") return { path: "", entries: [{ name: "src", path: "src", kind: "dir", size: null }] };
      if (path === "src") return { path: "src", entries: [{ name: "empty.ts", path: "src/empty.ts", kind: "file", size: 0 }] };
      return { path, entries: [] };
    });
    const state = view(); state.accessed_files = [{ path: "/project/src/empty.ts", access: "read" }];
    render(inspector(state));
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /src/ }));
    fireEvent.click(await screen.findByRole("treeitem", { name: /empty.ts/ }));
    expect(await screen.findByText("This file is empty.")).toBeTruthy();
    expect(file).toHaveBeenCalledWith("a", "src/empty.ts", undefined);
  });

  it("does not open a listed directory as a file", () => {
    const file = vi.spyOn(api, "file");
    const state = view(); state.accessed_files = [{ path: "web/src", access: "list", tool: "ls" }];
    render(inspector(state));
    // A bare listing is not counted as a used file.
    openPanel("files");
    expect(screen.queryByRole("treeitem", { name: /web\/src/ })).toBeNull();
    expect(file).not.toHaveBeenCalled();
  });

  it("counts accessed files once and changes separately", async () => {
    const state = view(); state.accessed_files = [
      ...Array.from({ length: 10 }, (_, index) => ({ path: `f${index}.ts`, access: "read" })),
      { path: "/project/f0.ts", access: "write" },
    ];
    render(<Inspector state={state} sessionId="a" open uncommitted={1} close={() => undefined} />);
    expect(screen.getByRole("button", { name: /^Files\s*10 used in this session$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Changes\s*1 uncommitted/ })).toBeTruthy();
  });

  it("shows the header's uncommitted count whichever view the Changes panel is in, and never 0 when it is unknown", async () => {
    vi.mocked(api.review).mockResolvedValue({ changes: ["a", "b", "c"].map((path) => ({ path, state: "task" })) });
    const shown = (uncommitted: number | null) => <Inspector state={view()} sessionId="a" open
      uncommitted={uncommitted} close={() => undefined} />;
    const { rerender } = render(shown(1));
    expect(screen.getByRole("button", { name: /^Changes\s*1 uncommitted/ })).toBeTruthy();
    openPanel("changes");
    pickChangeScope("session");
    expect(await screen.findByText("3 files")).toBeTruthy();
    expect(document.querySelector(".inspector-head .cnt")?.textContent).toBe("1");
    rerender(shown(null));
    openPanel("task");
    expect(screen.getByRole("button", { name: /^Changes\s*—/ })).toBeTruthy();
  });

  it("does not write a review action result into a different session", async () => {
    const pending = deferred<Awaited<ReturnType<typeof api.reviewAction>>>();
    vi.spyOn(api, "reviewAction").mockReturnValue(pending.promise);
    vi.mocked(api.review).mockResolvedValue({ changes: [{ path: "a.txt", state: "task", origin: "task", can_revert: true }], revision: "session-r1" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { rerender } = render(inspector(view()));
    openPanel("changes");
    pickChangeScope("session");
    fireEvent.click(await screen.findByRole("button", { name: /Undo \d+ available changes/ }));
    await waitFor(() => expect(api.reviewAction).toHaveBeenCalled());
    rerender(inspector(view("b")));
    await act(async () => { pending.resolve({ applied: false, results: [], error: "old session failed" }); });
    expect(screen.queryByText("old session failed")).toBeNull();
  });
});

describe("Inspector historical sessions", () => {
  it("reads a saved session's own directory for current file previews", async () => {
    vi.spyOn(api, "workspaces").mockResolvedValue({ selected_project_id: "other", projects: [
      { project_id: "other", name: "other", root: "/other" },
      { project_id: "project", name: "project", root: "/project", exists: true },
    ] });
    const tree = vi.spyOn(api, "tree").mockResolvedValue({ path: "", entries: [{ path: "a.txt", name: "a.txt", kind: "file", size: 10 }] });
    const file = vi.spyOn(api, "file").mockResolvedValue({ path: "a.txt", content: "current workspace bytes", binary: false });
    const checkout = [vi.spyOn(api, "workspaceTree"), vi.spyOn(api, "workspaceFile")];
    const saved = view("saved", false); saved.session.project_id = "project";
    render(inspector(saved));
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.txt/ }));
    expect(await screen.findByText("current workspace bytes")).toBeTruthy();
    expect(tree).toHaveBeenCalledWith("saved", "", "project");
    expect(file).toHaveBeenCalledWith("saved", "a.txt", "project");
    for (const call of checkout) expect(call).not.toHaveBeenCalled();
  });

  it("shows changes and permissions without starting it, and starts it before the first change", async () => {
    const order: string[] = [];
    const resume = vi.fn(async () => { order.push("resume"); });
    const grants = vi.spyOn(api, "grants").mockResolvedValue({
      version: "1", grants: [], effective_policy: [], permission_mode: "default", execution_mode: "sandbox",
      sandbox: { available: true, state: "ready", platform: "darwin", provider: "Seatbelt" },
    });
    const policy = vi.spyOn(api, "policy").mockImplementation(async () => {
      order.push("policy");
      return {} as Awaited<ReturnType<typeof api.policy>>;
    });
    render(<Inspector state={view("saved", false)} sessionId="saved" open close={vi.fn()} onResume={resume} />);
    openPanel("changes");
    expect((await screen.findAllByText("a.txt")).length).toBeGreaterThan(0);
    openPanel("permissions");
    await waitFor(() => expect(grants).toHaveBeenCalledWith("saved"));
    const modes = await screen.findAllByRole("radio");
    const other = modes.find((item) => item.getAttribute("aria-checked") !== "true" && !item.hasAttribute("disabled"));
    expect(resume).not.toHaveBeenCalled();

    fireEvent.click(other!);
    const confirm = screen.queryByRole("dialog")?.querySelector<HTMLElement>("button:last-of-type");
    if (confirm) fireEvent.click(confirm);
    await waitFor(() => expect(policy).toHaveBeenCalled());
    expect(order).toEqual(["resume", "policy"]);
  });

  it("marks changed files without resuming the session", async () => {
    vi.spyOn(api, "workspaces").mockResolvedValue({ selected_project_id: "project", projects: [{ project_id: "project", name: "project", root: "/project", exists: true }] });
    vi.spyOn(api, "tree").mockResolvedValue({ path: "", entries: [{ path: "a.txt", name: "a.txt", kind: "file", size: 10 }, { path: "b.txt", name: "b.txt", kind: "file", size: 10 }] });
    render(inspector(view("saved", false)));
    openPanel("files");
    const row = await screen.findByRole("treeitem", { name: /a.txt/ });
    await waitFor(() => expect(row.classList.contains("mod")).toBe(true));
    expect(row.querySelector(".st")?.textContent).toBe("M");
    expect(screen.getByRole("treeitem", { name: /b.txt/ }).querySelector(".st")).toBeNull();
    expect(api.changes).toHaveBeenCalledWith("saved");
  });

  it("opens a saved worktree through its owner without resuming or reading the checkout", async () => {
    vi.spyOn(api, "workspaces").mockResolvedValue({ selected_project_id: "other", projects: [] });
    const file = vi.spyOn(api, "file").mockResolvedValue({ path: "App.tsx", content: "saved tree", binary: false });
    const checkout = vi.spyOn(api, "workspaceFile");
    const state = view("saved", false);
    state.session.execution_root = "/worktrees/saved";
    state.session.project_id = "owner";
    const resume = vi.fn();
    render(<Inspector state={state} sessionId="saved" open close={vi.fn()} onResume={resume}
      focusPath="App.tsx" focusRequest={1} />);
    await waitFor(() => expect(file).toHaveBeenCalledWith("saved", "App.tsx", "owner"));
    expect(checkout).not.toHaveBeenCalled();
    expect(resume).not.toHaveBeenCalled();
  });

  it("does not substitute the project directory for a removed worktree", async () => {
    vi.spyOn(api, "workspaces").mockResolvedValue({ selected_project_id: "project", projects: [{ project_id: "project", name: "project", root: "/project" }] });
    const file = vi.spyOn(api, "workspaceFile");
    const state = view("saved", false); state.session.execution_root = "/worktrees/saved";
    state.session.recoverable = false;
    render(inspector(state));
    openPanel("files");
    expect(screen.getByRole("button", { name: "Filter files in this project" }).hasAttribute("disabled")).toBe(true);
    expect(screen.queryByRole("tree")).toBeNull();
    expect(screen.getByText(/Resume this session to browse/)).toBeTruthy(); expect(file).not.toHaveBeenCalled();
    openPanel("changes");
    expect(api.changes).not.toHaveBeenCalled();
    openPanel("context");
    expect(screen.getByText("This saved session has no context usage statistics.")).toBeTruthy();
    expect(screen.queryByText(/unknown \/ unknown/)).toBeNull();
  });
});

describe("Inspector files, context and visibility", () => {
  it("filters project files by name and opens a match", async () => {
    vi.spyOn(api, "search").mockResolvedValue({ kind: "file", results: [{ path: "src/deep/app.ts", name: "app.ts", kind: "file" }] });
    vi.spyOn(api, "file").mockResolvedValue({ path: "src/deep/app.ts", content: "one\ntwo", binary: false });
    render(inspector(view()));
    openPanel("files");
    fireEvent.click(screen.getByRole("button", { name: "Filter files in this project" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter files in this project" }), { target: { value: "app" } });
    fireEvent.click(await screen.findByRole("button", { name: /app.ts/ }));
    await screen.findByText("two");
    expect(api.search).toHaveBeenCalledWith("a", "app", "file", undefined);
    expect(document.querySelectorAll(".cv-row")).toHaveLength(2);
  });

  it("opens a changed file in Files from the row eye", async () => {
    vi.spyOn(api, "tree").mockResolvedValue({ path: "", entries: [{ path: "a.txt", name: "a.txt", kind: "file", size: 3 }] });
    vi.spyOn(api, "file").mockResolvedValue({ path: "a.txt", content: "workspace bytes", binary: false });
    render(inspector(view()));
    openPanel("changes");
    fireEvent.click(await screen.findByRole("button", { name: "View file" }));
    expect(shownPanel()).toBe("a.txt");
    expect(await screen.findByText("workspace bytes")).toBeTruthy();
  });

  it("jumps from a changed file preview to its diff", async () => {
    vi.spyOn(api, "tree").mockResolvedValue({ path: "", entries: [{ path: "a.txt", name: "a.txt", kind: "file", size: 3 }] });
    vi.spyOn(api, "file").mockResolvedValue({ path: "a.txt", content: "new", binary: false });
    vi.spyOn(api, "patch").mockResolvedValue(patch("new"));
    render(inspector(view()));
    openPanel("files");
    fireEvent.click(await screen.findByRole("treeitem", { name: /a.txt/ }));
    fireEvent.click(await screen.findByRole("button", { name: "View diff" }));
    expect(shownPanel()).toBe("Changes");
    expect(await screen.findByRole("region", { name: "Selected file" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /M a.txt/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("shows a preview estimate as a gauge with only the non-empty categories", () => {
    const state = view();
    state.context_breakdown = { total: 24000, limit: 128000, preview: true, categories: [
      { id: "system_prompt", tokens: 3000, share: 0.125 }, { id: "tool_schemas", tokens: 5000, share: 0.21 },
      { id: "output_reserve", tokens: 16000, share: 0.67 }, { id: "plan", tokens: 0, share: 0 },
    ] };
    render(inspector(state));
    openPanel("context");
    // The reply reserve is room kept free, so the gauge counts only the 8K the request takes.
    expect(screen.getByRole("img", { name: "6% of the context window used" })).toBeTruthy();
    // The short label carries the full meaning in its tooltip.
    expect(screen.getByTitle("Estimate before the next request").textContent).toBe("estimate");
    // What every request carries is folded until opened; the reserve is a single row.
    fireEvent.click(screen.getByRole("button", { name: /Sent every request/ }));
    const labels = [...document.querySelectorAll(".ctx-legend-label")].map((item) => item.textContent);
    expect(labels).toEqual(["Rules and instructions", "Tools"]);
    expect(screen.getByText("Reserved for reply")).toBeTruthy();
    // Free space is stated once, beside the total, rather than as a legend row.
    expect(document.querySelector(".ctx-sub")?.textContent).toBe("120K left");
    // Empty categories are left out rather than listed.
    expect(screen.queryByText(/Plan/)).toBeNull();
  });

  it("warns near the context limit", () => {
    const state = view();
    state.context_breakdown = { total: 120000, limit: 128000, categories: [{ id: "history", tokens: 120000, share: 1 }] };
    render(inspector(state));
    openPanel("context");
    expect(document.querySelector(".ctx-hero")?.classList.contains("danger")).toBe(true);
    expect(screen.getByText(/Close to the limit/)).toBeTruthy();
  });

  it("stays in the DOM when closed but out of reach, so it can animate", () => {
    render(<Inspector state={view()} sessionId="a" open={false} close={() => undefined} />);
    const panel = document.getElementById("workspace-inspector")!;
    expect(panel.classList.contains("is-closed")).toBe(true);
    expect(panel.hasAttribute("inert")).toBe(true);
    expect(screen.queryByRole("heading", { name: "Overview" })).toBeNull();
  });
});

describe("Inspector overview activity", () => {
  const subagents = Array.from({ length: 7 }, (_, index) => ({
    task_id: `task-${index}`, parent_id: null, tool_call_id: `spawn-${index}`, depth: 1, task: `Job ${index}`,
    status: index === 0 ? "running" : "completed",
  }));
  const shell = (index: number, code: number) => ({
    id: `t${index}`, kind: "shell", name: "shell", call_id: `call-${index}`, phase: code ? "failed" : "succeeded",
    arguments: { command: `step ${index}` }, result: { data: { exit_code: code } }, output: `output ${index}`, duration_ms: 40,
  });
  const names = (region: string) => [...screen.getByRole("region", { name: region })
    .querySelectorAll(".activity-name")].map((node) => node.textContent);

  it("lists every subagent, running first, then newest, and each opens its details and back", () => {
    const state = view();
    state.subagents = subagents;
    render(<Inspector state={state} sessionId="a" open close={() => undefined} />);
    const all = ["Job 0", "Job 6", "Job 5", "Job 4", "Job 3", "Job 2", "Job 1"];
    expect(names("Subagents")).toEqual(all);

    const list = () => document.querySelector<HTMLElement>(".activity-list")!;
    list().scrollTop = 120;
    fireEvent.scroll(list());
    fireEvent.click(screen.getByRole("button", { name: /Job 1/ }));
    expect(screen.getByRole("heading", { name: "Job 1" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    expect(names("Subagents")).toEqual(all);
    expect(list().scrollTop).toBe(120);
  });

  it("lists a command that still runs in the background once, with the way to its call", () => {
    const state = view();
    const server = { ...shell(3, 0), result: { data: { command_id: "cmd_1", output: "" } } };
    const over = { ...shell(4, 0), result: { data: { command_id: "cmd_2", output: "" } } };
    state.timeline = [shell(1, 0), server, over] as unknown as ViewState["timeline"];
    state.background_tasks = [{ number: 1, kind: "command", id: "cmd_1", name: "step 3", started_at: null, ports: [] }];
    const showMessage = vi.fn();
    render(<Inspector state={state} sessionId="a" open close={() => undefined} showMessage={showMessage} />);
    expect(names("Shell commands")).toEqual(["step 4", "step 1"]);
    const running = screen.getByRole("region", { name: "Running in the background" });
    fireEvent.click(within(running).getByRole("button", { name: "Show in conversation" }));
    expect(showMessage).toHaveBeenCalledWith({ callId: "call-3" });
  });

  it("says that a command left running has ended, and how when it failed", () => {
    const state = view();
    const left = (index: number, id: string) => ({ ...shell(index, 0), result: { data: { command_id: id, output: "" } } });
    const follow = (index: number, data: object) => ({
      id: `f${index}`, kind: "tool", name: "shell_output", call_id: `f${index}`, phase: "succeeded", result: { ok: true, data },
    });
    state.timeline = [left(1, "cmd_1"), left(2, "cmd_2"), left(3, "cmd_3"),
      follow(1, { command_id: "cmd_1", terminal: true, status: "cancelled", returncode: -15 }),
      follow(2, { command_id: "cmd_2", terminal: true, status: "failed", returncode: 3 }),
    ] as unknown as ViewState["timeline"];
    state.background_tasks = [];
    render(<Inspector state={state} sessionId="a" open close={() => undefined} />);
    const rows = [...document.querySelectorAll(".activity-status")].map((node) => node.textContent);
    expect(rows).toEqual(["Ended", "exit code 3", "Ended"]);
  });

  it("leaves out a call that came without a command, because nothing ran", () => {
    const state = view();
    const empty = { ...shell(2, 1), arguments: {}, result: {} };
    state.timeline = [shell(1, 0), empty] as unknown as ViewState["timeline"];
    render(<Inspector state={state} sessionId="a" open close={() => undefined} />);
    expect(names("Shell commands")).toEqual(["step 1"]);
  });

  it("shows the agent's commands, and opens one in place with its output, its place in the chat and the fix", () => {
    const state = view();
    state.timeline = [shell(1, 0), shell(2, 3)] as unknown as ViewState["timeline"];
    const showMessage = vi.fn();
    const onFeedback = vi.fn();
    render(<Inspector state={state} sessionId="a" open close={() => undefined} showMessage={showMessage}
      onFeedback={onFeedback} />);
    expect(names("Shell commands")).toEqual(["step 2", "step 1"]);

    fireEvent.click(screen.getByRole("button", { name: /step 2.*exit code 3/ }));
    expect(document.querySelector(".activity-entry.open .activity-cmd-line")?.textContent).toBe("$ step 2");
    expect(screen.getByText("output 2")).toBeTruthy();
    expect(screen.queryByText("output 1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ask agent to fix" }));
    expect(onFeedback).toHaveBeenCalledWith(expect.stringContaining("step 2"));
    fireEvent.click(screen.getAllByRole("button", { name: "Show in conversation" })[0]);
    expect(showMessage).toHaveBeenCalledWith({ callId: "call-2" });
  });

  it("says that a command waits for approval instead of calling it done", () => {
    const state = view();
    state.timeline = [{ ...shell(1, 0), phase: "awaiting_approval", result: null, output: "", duration_ms: null },
      shell(2, 0)] as unknown as ViewState["timeline"];
    render(<Inspector state={state} sessionId="a" open close={() => undefined} />);
    expect(names("Shell commands")).toEqual(["step 1", "step 2"]);
    expect(screen.getByRole("button", { name: /step 1.*Waiting for approval/ })).toBeTruthy();
  });

  it("locates a nested subagent at the card of the one the session started", () => {
    const state = view();
    state.subagents = [
      { task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed", task: "Top" },
      { task_id: "task-2", parent_id: "task-1", tool_call_id: "child", depth: 2, status: "completed", task: "Nested" },
    ];
    const showMessage = vi.fn();
    render(<Inspector state={state} sessionId="a" open close={() => undefined} showMessage={showMessage} />);
    const item = screen.getByRole("button", { name: /Nested/ }).closest<HTMLElement>(".activity-item")!;
    fireEvent.click(within(item).getByRole("button", { name: "Show in conversation" }));
    expect(showMessage).toHaveBeenCalledWith({ callId: "call-spawn", agentTaskId: "task-1" });
    expect(names("Subagents")).toHaveLength(2);
  });

  it("returns to the previous tab when a jumped subagent detail navigates back", () => {
    const state = view();
    state.subagents = [
      { task_id: "task-1", parent_id: null, tool_call_id: "call-spawn", depth: 1, status: "completed", task: "Audit" },
    ];
    const { rerender } = render(<Inspector state={state} sessionId="a" open close={() => undefined}
      tabRequest={{ tab: "changes", request: 1 }} />);
    expect(screen.getByRole("tab", { name: "Changes" }).getAttribute("aria-selected")).toBe("true");
    rerender(<Inspector state={state} sessionId="a" open close={() => undefined}
      tabRequest={{ tab: "changes", request: 1 }} subagentRequest={{ taskId: "task-1", request: 1 }} />);
    const back = screen.getByRole("button", { name: "Changes" });
    fireEvent.click(back);
    expect(screen.getByRole("tab", { name: "Changes" }).getAttribute("aria-selected")).toBe("true");
  });
});
