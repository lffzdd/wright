import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import type { ChangePatch, ChangesSummary, GitChange, ViewState } from "../../types";
import { OpenEditorContext } from "../code/openFile";
import { ChangesPanel } from "./ChangesPanel";

const view = (sessionId = "a"): ViewState => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: sessionId, status: "idle", active: true, execution_root: "/project" },
  history: [], active_turn: null, plan: {}, pending_interactions: [], notices: [], queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null, request_prompt_tokens: null,
    request_completion_tokens: null, request_total_tokens: null, context_tokens: null, context_limit: null },
});
const summary = (revision = "r1"): ChangesSummary => ({ git: true, revision, baseline: "HEAD", local_warning: false, changes: [{ path: "src/a.txt", status: "M", unstaged: true, additions: 2, deletions: 2, capabilities: { stage: true, unstage: false, discard: true, hunk: true } }] });
// The panel reads the staged and unstaged scopes separately; unstaged is "r1", staged is "s1".
const git = (unstaged: GitChange[], staged: GitChange[] = []) => vi.mocked(api.changes).mockImplementation(
  async (_id, scope) => scope === "staged"
    ? { ...summary("s1"), scope, changes: staged }
    : { ...summary(), scope, changes: unstaged });
const patch = (revision = "r1"): ChangePatch => ({ path: "src/a.txt", revision, binary: false, truncated: false, patch: "--- a/src/a.txt\n+++ b/src/a.txt\n@@ -1 +1 @@\n-old\n+new\n@@ -20 +20 @@\n-later old\n+later new\n" });
const deferred = <T,>() => {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
};
const panel = (state = view(), feedback?: (text: string) => void) => <ChangesPanel
  sessionId={state.session.session_id} state={state} onFeedback={feedback} />;
const scopeLabels: Record<string, string> = { git: "Uncommitted", session: "This session" };
const scope = (value: string) => fireEvent.click(screen.getByRole("radio", { name: scopeLabels[value] }));
const openFile = async () => fireEvent.click(await screen.findByRole("button", { name: /M\s*src\/a.txt/ }));

beforeEach(() => {
  setLocale("en");
  vi.spyOn(api, "changes").mockResolvedValue(summary());
  git(summary().changes);
  vi.spyOn(api, "patch").mockResolvedValue(patch());
  vi.spyOn(api, "review").mockResolvedValue({ changes: [], revision: "session-r1" });
  vi.spyOn(api, "reviewPatch").mockResolvedValue(patch("session-r1"));
  vi.spyOn(api, "changeAction").mockResolvedValue({ applied: true });
  vi.spyOn(api, "reviewAction").mockResolvedValue({ applied: true });
  vi.spyOn(window, "confirm").mockReturnValue(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Changes user workflow", () => {
  it("lays out each file as a restored-style head with git actions on the row", async () => {
    render(panel());
    const row = await screen.findByRole("button", { name: /M\s*src\/a.txt/ });
    expect(row.querySelector(".chev")).toBeTruthy();
    expect(row.querySelector(".changes-file-dir")?.textContent).toBe("src/");
    expect(row.querySelector("b")?.textContent).toBe("a.txt");
    expect(row.closest(".diff-file")?.classList.contains("is-collapsed")).toBe(true);
    expect(screen.queryByRole("button", { name: "View file src/a.txt" })).toBeNull();
    expect(screen.getByRole("button", { name: "Discard src/a.txt" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stage src/a.txt" })).toBeTruthy();
  });

  it("opens the file from the row eye without expanding the diff", async () => {
    const onOpenFile = vi.fn();
    render(<ChangesPanel sessionId="a" state={view()} onOpenFile={onOpenFile} />);
    fireEvent.click(await screen.findByRole("button", { name: "View file" }));
    expect(onOpenFile).toHaveBeenCalledWith("src/a.txt");
    expect(screen.queryByRole("region", { name: "Selected file" })).toBeNull();
  });

  it("reads its list again when the header's count moves away from it, once per move", async () => {
    const at = (uncommitted: number | null) => <ChangesPanel sessionId="a" state={view()} uncommitted={uncommitted} />;
    const { rerender } = render(at(1));
    expect(await screen.findByText("1 file")).toBeTruthy();
    const calls = () => vi.mocked(api.changes).mock.calls.length;
    const first = calls();
    rerender(at(3)); // Git keeps listing one file: no loop
    await waitFor(() => expect(calls()).toBe(first + 2));
    await act(async () => { await Promise.resolve(); });
    rerender(at(null));
    rerender(at(1));
    await act(async () => { await Promise.resolve(); });
    expect(calls()).toBe(first + 2);
  });

  it("reports a list that differs from the header's count, and an undo", async () => {
    const changed = vi.fn();
    vi.mocked(api.review).mockResolvedValue({ revision: "session-r1",
      changes: [{ path: "src/a.txt", state: "task", origin: "task", can_revert: true }] });
    const at = (uncommitted: number) => <ChangesPanel sessionId="a" state={view()} uncommitted={uncommitted}
      onChanged={changed} />;
    const { rerender } = render(at(1));
    await screen.findByText("1 file");
    expect(changed).not.toHaveBeenCalled();
    rerender(at(2));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    scope("session");
    fireEvent.click(await screen.findByRole("button", { name: "Undo session edits src/a.txt" }));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(2));
  });

  it("counts a single changed file in the singular", async () => {
    git([{ path: "a.txt", status: "??", untracked: true, unstaged: true, additions: 1, deletions: 0 }]);
    render(panel());
    expect(await screen.findByText("1 file")).toBeTruthy();
  });

  it("lists staged and unstaged changes as separate groups and marks a partially staged file in both", async () => {
    git([
      { path: "src/a.txt", status: "M", unstaged: true, additions: 1, deletions: 0 },
      { path: "b.txt", status: "??", untracked: true, unstaged: true, additions: 1, deletions: 0 },
    ], [{ path: "src/a.txt", status: "M", staged: true, additions: 2, deletions: 1 }]);
    render(panel());
    const staged = await screen.findByRole("region", { name: "Staged" });
    const unstaged = screen.getByRole("region", { name: "Unstaged" });
    expect(staged.querySelectorAll(".changes-file")).toHaveLength(1);
    expect(unstaged.querySelectorAll(".changes-file")).toHaveLength(2);
    expect(screen.getAllByText("Partially staged")).toHaveLength(2);
    expect(screen.getByText("New")).toBeTruthy();
    expect(screen.getByText("2 files")).toBeTruthy();
    expect(staged.querySelector("b")?.textContent).toBe("a.txt");
    expect(staged.querySelector(".changes-file-dir")?.textContent).toBe("src/");
  });

  it("shows untracked files as additions and opens the diff under its row", async () => {
    git([
      { path: "src/app.ts", status: "M", unstaged: true, additions: 3, deletions: 1 },
      { path: "pkg/static/assets/index-1.js", status: "??", untracked: true, unstaged: true, additions: 1, deletions: 0 },
      { path: "pkg/static/assets/index-2.css", status: "D", unstaged: true, additions: 0, deletions: 1 },
    ]);
    render(panel());
    const unstaged = await screen.findByRole("region", { name: "Unstaged" });
    expect(unstaged.querySelectorAll(".changes-file")).toHaveLength(3);
    expect(screen.getByRole("button", { name: /^A pkg\/static\/assets\/index-1.js/ })).toBeTruthy();
    const row = screen.getByRole("button", { name: /M src\/app.ts/ });
    fireEvent.click(row);
    const detail = await screen.findByRole("region", { name: "Selected file" });
    expect(row.closest(".diff-file")?.contains(detail)).toBe(true);
    fireEvent.click(row);
    expect(screen.queryByRole("region", { name: "Selected file" })).toBeNull();
  });

  it("keeps several diffs open at once and expands or collapses them all", async () => {
    git([
      { path: "src/a.txt", status: "M", unstaged: true, additions: 1, deletions: 1 },
      { path: "src/b.txt", status: "M", unstaged: true, additions: 1, deletions: 1 },
    ]);
    vi.mocked(api.patch).mockImplementation(async (_id, path) => ({ ...patch(), path, patch: `--- a/${path}\n+++ b/${path}\n@@ -1 +1 @@\n-old\n+${path} new\n` }));
    render(panel());
    fireEvent.click(await screen.findByRole("button", { name: /M src\/a.txt/ }));
    fireEvent.click(screen.getByRole("button", { name: /M src\/b.txt/ }));
    expect(await screen.findByText("src/a.txt new")).toBeTruthy();
    expect(await screen.findByText("src/b.txt new")).toBeTruthy();
    expect(screen.getAllByRole("region", { name: "Selected file" })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Collapse all diffs" }));
    expect(screen.queryByRole("region", { name: "Selected file" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Expand all diffs" }));
    expect(screen.getAllByRole("region", { name: "Selected file" })).toHaveLength(2);
    // Reopening reuses the diffs fetched for this listing.
    expect(api.patch).toHaveBeenCalledTimes(2);
  });

  it("puts a lone group's bulk actions in the summary header", async () => {
    render(panel());
    await screen.findByRole("button", { name: /M\s*src\/a.txt/ });
    const head = document.querySelector(".changes-summary")!;
    expect(within(head as HTMLElement).getByRole("button", { name: "Stage all" })).toBeTruthy();
    expect(document.querySelector(".changes-group-head")).toBeNull();
  });

  it("keeps the file list on screen when the session starts running", async () => {
    const { rerender } = render(panel());
    expect(await screen.findByRole("button", { name: /M\s*src\/a.txt/ })).toBeTruthy();
    const calls = vi.mocked(api.changes).mock.calls.length;
    rerender(panel({ ...view(), session: { ...view().session, execution: "running" } }));
    expect(screen.getByRole("button", { name: /M\s*src\/a.txt/ })).toBeTruthy();
    expect(screen.queryByText("Loading…")).toBeNull();
    expect(vi.mocked(api.changes).mock.calls.length).toBe(calls);
  });

  it("acts on the staged part of a file with the staged revision", async () => {
    git([{ path: "src/a.txt", status: "M", unstaged: true }], [{ path: "src/a.txt", status: "M", staged: true }]);
    vi.mocked(api.patch).mockResolvedValue(patch("s1"));
    render(panel());
    const staged = await screen.findByRole("region", { name: "Staged" });
    fireEvent.click(staged.querySelector(".changes-file")!);
    await screen.findByText("later new");
    expect(api.patch).toHaveBeenCalledWith("a", "src/a.txt", "staged");
    expect(within(staged).queryByRole("button", { name: /^Stage src\/a.txt$/ })).toBeNull();
    fireEvent.click(within(staged).getByRole("button", { name: "Unstage src/a.txt" }));
    await waitFor(() => expect(api.changeAction).toHaveBeenCalledWith("a", expect.objectContaining({ action: "unstage", scope: "staged", paths: ["src/a.txt"], expected_revision: "s1" })));
  });

  it("shows only the selected scope and keeps old baseline files out of session edits", async () => {
    git([]);
    vi.mocked(api.review).mockResolvedValue({ revision: "session-r1", changes: [
      { path: "existing.txt", state: "preexisting", origin: "preexisting" },
      { path: "outside.txt", state: "external", origin: "external" },
      { path: "agent.txt", state: "conflict", origin: "task", can_revert: false, reason: "Edited elsewhere" },
    ] });
    render(panel());
    expect(await screen.findByText("No uncommitted changes.")).toBeTruthy();
    expect(api.review).not.toHaveBeenCalled();
    scope("session");
    expect(await screen.findByRole("button", { name: /M\s*agent.txt/ })).toBeTruthy();
    expect(screen.queryByText("existing.txt")).toBeNull();
    expect(screen.queryByText("outside.txt")).toBeNull();
    expect(screen.queryByText("No uncommitted changes.")).toBeNull();
    expect((screen.getByRole("button", { name: /Undo \d+ available changes/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows failed requests as failures instead of clean workspaces", async () => {
    vi.mocked(api.changes).mockRejectedValue(new Error("Cannot read this worktree"));
    render(panel());
    expect((await screen.findByRole("alert")).textContent).toBe("Cannot read this worktree");
    expect(screen.queryByText("No uncommitted changes.")).toBeNull();
  });

  it("keeps a late diff from the Git view out of the session view", async () => {
    const pending = deferred<ChangePatch>();
    vi.mocked(api.patch).mockReturnValueOnce(pending.promise);
    render(panel());
    await openFile();
    scope("session");
    await screen.findByText("No recorded Agent edits in this session.");
    await act(async () => { pending.resolve(patch()); });
    expect(screen.queryByText("later new")).toBeNull();
    expect(api.patch).toHaveBeenCalledWith("a", "src/a.txt", "unstaged");
  });

  it("stages an exact server hunk with the displayed revision and scope", async () => {
    render(panel());
    await openFile();
    const hunks = await screen.findAllByRole("button", { name: "Stage hunk" });
    fireEvent.click(hunks[1]);
    await waitFor(() => expect(api.changeAction).toHaveBeenCalledWith("a", expect.objectContaining({ action: "stage", scope: "unstaged", paths: ["src/a.txt"], expected_revision: "r1", hunk: 1 })));
    expect(api.reviewAction).not.toHaveBeenCalled();
  });

  it("requires a discard confirmation that identifies the disk and index impact", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    render(panel());
    await openFile();
    await screen.findByText("later new");
    fireEvent.click(screen.getByRole("button", { name: "Discard src/a.txt" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("Files will return to the staged version"));
    expect(api.changeAction).not.toHaveBeenCalled();
  });

  it("disables file actions when the selected diff has a newer revision", async () => {
    vi.mocked(api.patch).mockResolvedValue(patch("r2"));
    render(panel());
    await openFile();
    expect(await screen.findByText("The diff changed after the list loaded. Refresh before acting.")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Stage hunk" }).every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
  });

  it("undoes a rename pair from a session revision without sending a Git discard", async () => {
    vi.mocked(api.review).mockResolvedValue({ revision: "session-r1", changes: [
      { path: "src/a.txt", state: "task", origin: "task", kind: "add", display_kind: "rename", rename_with: "src/old.txt", can_revert: true },
      { path: "src/old.txt", state: "task", origin: "task", kind: "delete", display_kind: "rename", rename_with: "src/a.txt", can_revert: true },
    ] });
    render(panel());
    scope("session");
    fireEvent.click(await screen.findByRole("button", { name: /Undo \d+ available changes/ }));
    await waitFor(() => expect(api.reviewAction).toHaveBeenCalledWith("a", "revert", ["src/a.txt", "src/old.txt"], "session-r1"));
    expect(api.changeAction).not.toHaveBeenCalled();
  });

  it("reports binary data explicitly without pretending it has no diff", async () => {
    vi.mocked(api.patch).mockResolvedValue({ ...patch(), patch: "", binary: true });
    render(panel());
    await openFile();
    expect(await screen.findByText("Binary change. A text diff is unavailable.")).toBeTruthy();
    expect(screen.queryByText("No diff available.")).toBeNull();
  });

  it("adds a line-specific feedback draft without applying or submitting anything", async () => {
    const feedback = vi.fn();
    render(panel(view(), feedback));
    await openFile();
    await screen.findByText("later new");
    expect(screen.queryByRole("button", { name: "Expand diff" })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText(/diff --git/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Comment on New line 20" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Give feedback" }), { target: { value: "Keep the original wording here" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to message" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(feedback).toHaveBeenCalledWith(expect.stringContaining("src/a.txt:20"));
    expect(feedback).toHaveBeenCalledWith(expect.stringContaining("Keep the original wording here"));
    expect(api.changeAction).not.toHaveBeenCalled();
    expect(api.reviewAction).not.toHaveBeenCalled();
  });

  it("commits the displayed staged snapshot with a message and does not stage other files", async () => {
    git([], summary().changes);
    render(panel());
    await screen.findByText("Commit message");
    await screen.findByRole("button", { name: /M\s*src\/a.txt/ });
    const commit = screen.getByRole("button", { name: "Commit 1 file" }) as HTMLButtonElement;
    expect(commit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Commit message"), { target: { value: "Fix parser" } });
    fireEvent.click(commit);
    await waitFor(() => expect(api.changeAction).toHaveBeenCalledWith("a", expect.objectContaining({ action: "commit", scope: "staged", message: "Fix parser", expected_revision: "s1", confirm: true })));
    expect(vi.mocked(api.changeAction).mock.calls.every((call) => call[1].action === "commit")).toBe(true);
  });

  it("submits the commit with Ctrl+Enter and hides the commit bar without staged files", async () => {
    git([], summary().changes);
    const { unmount } = render(panel());
    const field = await screen.findByLabelText("Commit message");
    fireEvent.change(field, { target: { value: "Fix parser" } });
    fireEvent.keyDown(field, { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(api.changeAction).toHaveBeenCalledWith("a", expect.objectContaining({ action: "commit" })));
    unmount();
    git(summary().changes);
    render(panel());
    await screen.findByRole("button", { name: /M\s*src\/a.txt/ });
    expect(screen.queryByLabelText("Commit message")).toBeNull();
  });

  it("groups a long list by directory and shows only file names under each header", async () => {
    const rows = (dir: string, count: number) => Array.from({ length: count }, (_, index) => (
      { path: `${dir}f${index}.ts`, status: "M", unstaged: true, additions: 1, deletions: 0 }));
    git([...rows("src/a/", 6), ...rows("src/b/", 4), ...rows("", 1), ...rows(".github/", 1)]);
    render(panel());
    const unstaged = await screen.findByRole("region", { name: "Unstaged" });
    const dirs = [...unstaged.querySelectorAll<HTMLDetailsElement>("details.changes-dir")];
    expect(dirs.map((item) => item.querySelector("bdi")?.textContent)).toEqual(["src/a/", "src/b/"]);
    expect(dirs.every((item) => item.open)).toBe(true);
    expect(dirs[0].querySelectorAll(".changes-file")).toHaveLength(6);
    expect(dirs[0].querySelector(".changes-file-dir")?.textContent).toBe("");
    // A directory with one file gets no header: the row keeps its full path, sorted among the folds.
    const lone = screen.getByRole("button", { name: /M \.github\/f0.ts/ });
    expect(lone.closest("details")).toBeNull();
    expect(lone.querySelector(".changes-file-dir")?.textContent).toBe(".github/");
    const root = screen.getByRole("button", { name: /M f0.ts/ });
    expect(lone.compareDocumentPosition(root) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(root.compareDocumentPosition(dirs[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("does not let a previous session's action report overwrite the new session", async () => {
    const pending = deferred<Awaited<ReturnType<typeof api.changeAction>>>();
    vi.mocked(api.changeAction).mockReturnValue(pending.promise);
    const { rerender } = render(panel());
    fireEvent.click(await screen.findByRole("button", { name: "Stage all" }));
    rerender(panel(view("b")));
    await act(async () => { pending.resolve({ applied: false, error: "old session failure" }); });
    expect(screen.queryByText("old session failure")).toBeNull();
  });

  it("blocks actions while the Agent is writing files", async () => {
    const state = view(); state.session.execution = "running";
    render(panel(state));
    const stage = await screen.findByRole("button", { name: "Stage all" }) as HTMLButtonElement;
    expect(stage.disabled).toBe(true);
    expect(screen.getByText("File actions are available when the session is idle and connected.")).toBeTruthy();
  });

  it("does not silently skip unsupported files in a bulk discard", async () => {
    const result = summary();
    result.changes.push({ path: "linked.txt", status: "M", unstaged: true, capabilities: { stage: false, discard: false, hunk: false }, reason: "Linked file cannot be changed here" });
    git(result.changes);
    render(panel());
    expect((await screen.findByRole("button", { name: "Discard all" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Some files do not support this operation. Inspect them individually; the bulk action is disabled.")).toBeTruthy();
    expect(api.changeAction).not.toHaveBeenCalled();
  });

  it("requires the server's hunk capability before offering partial mutations", async () => {
    const result = summary(); result.changes[0].capabilities = undefined;
    git(result.changes);
    render(panel());
    await openFile(); await screen.findByText("later new");
    expect(screen.queryByRole("button", { name: "Stage hunk" })).toBeNull();
  });

  it("does not display missing snapshots as an empty diff", async () => {
    vi.mocked(api.patch).mockResolvedValue({ ...patch(), patch: "", unavailable: true, reason: "Stored snapshot is missing" });
    render(panel()); await openFile();
    expect(await screen.findByText("Stored snapshot is missing")).toBeTruthy();
    expect(screen.getByText("Unavailable")).toBeTruthy();
    expect(screen.queryByText("No diff available.")).toBeNull();
  });
});

describe("Reviewing a list of files", () => {
  const listed = (path: string, brought?: string): GitChange => ({ path, status: "M", additions: 1, deletions: 1, patch: brought });
  const row = (name: string) => screen.findByRole("button", { name: new RegExp(`M\\s*${name}`) });

  it("opens the short diffs that came with the list and leaves the others closed", async () => {
    git([listed("a.txt", patch().patch), listed("long.txt")]);
    render(panel());
    expect((await row("a.txt")).closest(".diff-file")?.querySelector(".diff-table")).toBeTruthy();
    expect((await row("long.txt")).closest(".diff-file")?.classList.contains("is-collapsed")).toBe(true);
    expect(api.patch).not.toHaveBeenCalled();
  });

  it("keeps a file closed that the person closed, and opens a new one, when the list is read again", async () => {
    git([listed("a.txt", patch().patch)]);
    render(panel());
    fireEvent.click(await row("a.txt"));
    git([listed("a.txt", patch().patch), listed("b.txt", patch().patch)]);
    fireEvent.click(screen.getByRole("button", { name: "Refresh changes" }));
    expect((await row("b.txt")).closest(".diff-file")?.querySelector(".diff-table")).toBeTruthy();
    expect((await row("a.txt")).closest(".diff-file")?.classList.contains("is-collapsed")).toBe(true);
  });

  it("asks again only for an open diff that is out of date and did not come with the list", async () => {
    git([listed("a.txt", patch().patch), listed("long.txt")]);
    vi.mocked(api.patch).mockResolvedValue({ ...patch(), path: "long.txt" });
    render(panel());
    await waitFor(() => expect(screen.getAllByRole("region", { name: "Selected file" })).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: /M\s*long.txt/ }));
    await waitFor(() => expect(api.patch).toHaveBeenCalledTimes(1));
    const refreshed = async () => {
      const before = vi.mocked(api.changes).mock.calls.length;
      fireEvent.click(screen.getByRole("button", { name: "Refresh changes" }));
      await waitFor(() => expect(vi.mocked(api.changes).mock.calls.length).toBe(before + 2));
      await act(async () => { await Promise.resolve(); });
    };
    await refreshed();
    expect(api.patch).toHaveBeenCalledTimes(1);

    vi.mocked(api.changes).mockImplementation(async (_id, scope) => ({ ...summary("r2"), scope,
      changes: scope === "staged" ? [] : [listed("a.txt", patch().patch), listed("long.txt")] }));
    await refreshed();
    await waitFor(() => expect(api.patch).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.patch).mock.calls.map((call) => call[1])).toEqual(["long.txt", "long.txt"]);
  });

  it("draws a diff only once it is about to come into view, and keeps it then", async () => {
    let seen: (() => void) | undefined;
    vi.stubGlobal("IntersectionObserver", class {
      constructor(private tell: (entries: Array<{ isIntersecting: boolean }>) => void) {}
      observe() { seen = () => this.tell([{ isIntersecting: true }]); }
      disconnect() {}
    });
    try {
      git([listed("a.txt", patch().patch)]);
      render(panel());
      const detail = await screen.findByRole("region", { name: "Selected file" });
      expect(detail.querySelector(".diff-table")).toBeNull();
      await waitFor(() => expect(seen).toBeDefined());
      act(() => seen?.());
      expect(detail.querySelector(".diff-table")).toBeTruthy();
    } finally { vi.unstubAllGlobals(); }
  });

  it("shows the last turn and the whole branch for reading only", async () => {
    vi.mocked(api.review).mockResolvedValue({ changes: [{ path: "turn.txt", kind: "modify", patch: patch().patch }] });
    render(panel());
    fireEvent.click(screen.getByRole("radio", { name: "Last turn" }));
    await screen.findByRole("button", { name: /turn\.txt/, pressed: true });
    expect(api.review).toHaveBeenLastCalledWith("a", { scope: "turn", patches: true });
    expect(screen.queryByRole("button", { name: /Undo|Discard|Stage/ })).toBeNull();

    vi.mocked(api.changes).mockResolvedValue({ ...summary(), baseline: "origin/main",
      changes: [{ ...listed("branch.txt", patch().patch), capabilities: {} }] });
    fireEvent.click(screen.getByRole("radio", { name: "Branch" }));
    await row("branch.txt");
    expect(screen.getByText("compared with origin/main")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Undo|Discard|Stage/ })).toBeNull();
  });

  it("opens a file in the editor at its first change", async () => {
    const open = vi.fn();
    git([listed("a.txt", "@@ -8,3 +8,3 @@\n same\n-old\n+new\n")]);
    render(<OpenEditorContext value={{ open, resolved: null, installed: [] }}>{panel()}</OpenEditorContext>);
    fireEvent.click(await screen.findByRole("button", { name: "Open in editor a.txt" }));
    expect(open).toHaveBeenCalledWith("a.txt", 9);
  });

  it("labels and switches installed code editors on OpenInEditor", async () => {
    const open = vi.fn();
    git([listed("a.txt", "@@ -8,3 +8,3 @@\n same\n-old\n+new\n")]);
    render(<OpenEditorContext value={{ open, resolved: "cursor", installed: ["cursor", "vscode"] }}>{panel()}</OpenEditorContext>);
    const button = await screen.findByRole("button", { name: "Open in Cursor a.txt" });
    expect(button.getAttribute("data-tip")).toContain("Right-click to switch");
    fireEvent.click(button);
    expect(open).toHaveBeenCalledWith("a.txt", 9);
    fireEvent.contextMenu(button);
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "Open in VS Code" }));
    expect(open).toHaveBeenLastCalledWith("a.txt", 9, "vscode");
  });
});
