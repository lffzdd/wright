import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import { setLocale } from "../../../i18n";
import { DialogHost } from "../../ui/dialogs";
import { BranchBar } from "./BranchBar";
import { branchApi, type BranchState, type PullRequest } from "./branchApi";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const COMMIT = "a".repeat(40);
const stateOf = (patch: Partial<BranchState> = {}): BranchState => ({
  branch: "wright/s", base: "main", remote: "git@github.com:me/app.git", commits: 2, unpushed: 2, pushed: false,
  behind: false, uncommitted: 1, merged: false, can_merge: true, subjects: ["add notes", "tidy"], title: "Notes", template: "", ...patch,
});
const pullOf = (patch: Partial<PullRequest> = {}): PullRequest => ({
  number: 7, title: "Add notes", url: "https://github.com/me/app/pull/7", state: "open", draft: false, base: "main",
  commit: COMMIT, checks: [], remarks: [], review: "", merge: "ready", ...patch,
});

async function show(state: BranchState, pull: PullRequest | null = null, busy = false) {
  vi.spyOn(branchApi, "state").mockResolvedValue(state);
  const pullRequest = vi.spyOn(branchApi, "pullRequest").mockResolvedValue({ pull_request: pull });
  const onAsk = vi.fn(), onChanged = vi.fn();
  render(<><BranchBar sessionId="s" worktree busy={busy} changed={1} onAsk={onAsk} onChanged={onChanged} />
    <DialogHost /></>);
  if (!busy) await screen.findByTitle(/^wright\/s/);
  if (pull) await screen.findByRole("region", { name: `Pull request ${pull.number}` });
  return { onAsk, onChanged, pullRequest };
}
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

it("opens a pull request with what is left, in words the model wrote", async () => {
  const { onChanged, pullRequest } = await show(stateOf());
  expect(screen.getByText("2 commits · 2 not pushed")).toBeTruthy();
  expect(pullRequest).not.toHaveBeenCalled();
  click("Create PR");
  const title = await screen.findByLabelText<HTMLInputElement>("Title");
  expect(title.value).toBe("Notes");
  expect(screen.getByLabelText<HTMLTextAreaElement>("Description").value).toBe("- add notes\n- tidy");
  vi.spyOn(branchApi, "text").mockResolvedValue({ title: "Add notes", body: "Why." });
  click("Write it for me");
  await waitFor(() => expect(title.value).toBe("Add notes"));
  const open = vi.spyOn(branchApi, "open").mockRejectedValueOnce(new Error("not signed in")).mockResolvedValue({ url: "", number: 7 });
  fireEvent.submit(title.form!);
  expect((await screen.findByRole("alert")).textContent).toBe("not signed in");
  fireEvent.submit(title.form!);
  // It stands there at once, though GitHub has not told about it yet.
  vi.mocked(branchApi.state).mockResolvedValue(stateOf({ pushed: true, unpushed: 0, uncommitted: 0 }));
  pullRequest.mockReturnValue(new Promise(() => undefined));
  expect(await screen.findByRole("region", { name: "Pull request 7" })).toBeTruthy();
  await waitFor(() => expect(onChanged).toHaveBeenCalled());
  expect(open).toHaveBeenLastCalledWith("s", { title: "Add notes", body: "Why.", draft: false, include_uncommitted: true });
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("needs something to propose", async () => {
  await show(stateOf({ commits: 0, unpushed: 0, uncommitted: 1 }));
  click("Create PR");
  const box = await screen.findByLabelText("Commit the 1 uncommitted files too");
  const create = () => screen.getAllByRole<HTMLButtonElement>("button", { name: "Create PR" }).pop()!;
  expect(create().disabled).toBe(false);
  fireEvent.click(box);
  expect(create().disabled).toBe(true);
});

it("names the files of a conflict and hands them to the agent", async () => {
  const { onAsk } = await show(stateOf({ remote: "" }));
  const merge = vi.spyOn(branchApi, "mergeHere").mockResolvedValue({ merged: false, conflicts: ["a.py", "b.py"] });
  click("Merge into local main");
  await screen.findByRole("alertdialog");
  click("Merge");
  expect(await screen.findByText(/both changed a\.py, b\.py/)).toBeTruthy();
  expect(merge).toHaveBeenCalledWith("s", "Notes");
  click("Resolve in chat");
  expect(onAsk).toHaveBeenCalledWith(expect.stringContaining("Merge main into the current branch"));
});

it("shows failed checks first and sends their logs along", async () => {
  const check = (name: string, state: "passed" | "failed") => ({ name, state, url: `https://ci.test/${name}`, summary: "" });
  const { onAsk } = await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 0 }), pullOf({
    checks: [check("lint", "passed"), check("test", "failed")],
    remarks: [{ author: "ann", text: "why?", url: "", path: "a.py", line: 3 }],
  }));
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["test", "lint", "anna.py:3why?"]);
  expect(screen.queryByRole("button", { name: "Create PR" })).toBeNull();
  const problems = vi.spyOn(branchApi, "problems").mockResolvedValue({ name: "pr-7-checks.log", text: "boom" });
  const upload = vi.spyOn(api, "uploadDocument").mockResolvedValue({ id: "d", filename: "pr-7-checks.log" });
  click("Fix in chat");
  await waitFor(() => expect(onAsk).toHaveBeenCalledWith(
    expect.stringContaining("failed checks of pull request #7"), { id: "d", filename: "pr-7-checks.log" }));
  expect(problems).toHaveBeenCalledWith("s", "checks");
  expect(upload.mock.calls[0][1].name).toBe("pr-7-checks.log");
});

it("merges what was shown, then cleans up", async () => {
  await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 0 }), pullOf());
  const merge = vi.spyOn(branchApi, "merge").mockResolvedValue({ merged: true });
  vi.spyOn(branchApi, "pullRequest").mockResolvedValue({ pull_request: pullOf({ state: "merged" }) });
  click("Merge PR");
  await screen.findByRole("alertdialog");
  click("Merge");
  await waitFor(() => expect(merge).toHaveBeenCalledWith("s", COMMIT));
  const finish = vi.spyOn(branchApi, "finish").mockResolvedValue({ removed: true, reason: "", path: "/tree" });
  fireEvent.click(await screen.findByRole("button", { name: "Clean up" }));
  await screen.findByRole("alertdialog");
  fireEvent.click(screen.getAllByRole("button", { name: "Clean up" }).pop()!);
  await waitFor(() => expect(finish).toHaveBeenCalledWith("s"));
});

it.each([{ draft: true }, { merge: "blocked" as const }])("does not offer a merge that GitHub would refuse: %o", async (patch) => {
  await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 0 }), pullOf(patch));
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Merge PR" }).disabled).toBe(true);
});

it("asks GitHub again when the changes were read again", async () => {
  vi.spyOn(branchApi, "state").mockResolvedValue(stateOf({ pushed: true, unpushed: 0 }));
  const pullRequest = vi.spyOn(branchApi, "pullRequest").mockResolvedValue({ pull_request: null });
  const bar = (changed: number) => <BranchBar sessionId="s" worktree busy={false} changed={changed}
    onChanged={vi.fn()} />;
  const { rerender } = render(bar(1));
  await waitFor(() => expect(pullRequest).toHaveBeenCalled());
  pullRequest.mockResolvedValue({ pull_request: pullOf() });
  rerender(bar(2));
  expect(await screen.findByRole("region", { name: "Pull request 7" })).toBeTruthy();
});

it("stays away on the main branch until there is something to push", async () => {
  vi.spyOn(branchApi, "state").mockResolvedValue({ branch: "main", base: "", remote: "origin", unpushed: 0 });
  const bar = (changed: number) => <BranchBar sessionId="s" worktree={false} busy={false} changed={changed}
    onChanged={vi.fn()} />;
  const { container, rerender } = render(bar(1));
  await waitFor(() => expect(branchApi.state).toHaveBeenCalled());
  expect(container.textContent).toBe("");
  vi.mocked(branchApi.state).mockResolvedValue({ branch: "main", base: "", remote: "origin", unpushed: 2 });
  rerender(bar(2));
  expect(await screen.findByRole("button", { name: "Push 2" })).toBeTruthy();
});

it("reads nothing while the session works", async () => {
  await show(stateOf(), null, true);
  expect(branchApi.state).not.toHaveBeenCalled();
});

it("commits and pushes a fix to the open pull request", async () => {
  vi.spyOn(branchApi, "message").mockResolvedValue({ message: "note the change" });
  const push = vi.spyOn(branchApi, "push").mockResolvedValue(stateOf());
  await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 1 }), pullOf());
  expect(screen.getByRole("button", { name: "Merge PR" }).classList.contains("primary")).toBe(false);
  click("Commit and push");
  const message = await screen.findByLabelText<HTMLTextAreaElement>("Commit message");
  await waitFor(() => expect(message.value).toBe("note the change"));
  fireEvent.submit(message.form!);
  await waitFor(() => expect(push).toHaveBeenCalledWith("s", "note the change"));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("keeps the message that was typed while one was being written", async () => {
  let written!: (value: { message: string }) => void;
  vi.spyOn(branchApi, "message").mockReturnValue(new Promise((done) => { written = done; }));
  await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 1 }), pullOf());
  click("Commit and push");
  const message = await screen.findByLabelText<HTMLTextAreaElement>("Commit message");
  fireEvent.change(message, { target: { value: "mine" } });
  await act(async () => written({ message: "theirs" }));
  expect(message.value).toBe("mine");
});

it("says that checks failed where GitHub would merge anyway", async () => {
  await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 0 }),
    pullOf({ checks: [{ name: "test", state: "failed", url: "", summary: "" }] }));
  expect(screen.getByText("Checks have failed")).toBeTruthy();
});

it("takes a resolved comment away at once, and brings it back when GitHub refuses", async () => {
  const remark = { author: "ann", text: "why?", url: "", path: "a.py", line: 3, thread: "T1" };
  await show(stateOf({ pushed: true, unpushed: 0, uncommitted: 0 }), pullOf({ remarks: [remark] }));
  let refuse!: (reason: Error) => void;
  const resolve = vi.spyOn(branchApi, "resolve").mockReturnValue(new Promise((_done, fail) => { refuse = fail; }));
  click("Mark as resolved");
  expect(screen.queryByText("why?")).toBeNull();
  await waitFor(() => expect(resolve).toHaveBeenCalledWith("s", "T1"));
  refuse(new Error("not allowed"));
  expect(await screen.findByText("why?")).toBeTruthy();
  expect(screen.getByText("not allowed")).toBeTruthy();
});
