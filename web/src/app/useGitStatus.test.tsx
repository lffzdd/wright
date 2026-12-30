import { act, cleanup, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { SessionBranch } from "../components/session/SessionBranch";
import { setLocale } from "../i18n";
import { applyEvent } from "../reducer";
import type { GitStatus, ViewState } from "../types";
import { RETRY_MS, SETTLE_MS, useGitStatus } from "./useGitStatus";

const view = (patch: Partial<ViewState> = {}, session: Partial<ViewState["session"]> = {}): ViewState => ({
  stream_id: "s", last_seq: 0, seen: [], connection: "connected",
  session: { session_id: "a", status: "idle", execution: "idle", active: true, ...session },
  history: [], active_turn: null, plan: {}, pending_interactions: [], notices: [], queued_commands: [], queue_depth: 0,
  usage: { prompt_tokens: null, completion_tokens: null, total_tokens: null, request_prompt_tokens: null,
    request_completion_tokens: null, request_total_tokens: null, context_tokens: null, context_limit: null }, ...patch,
});
const status = (count: number | null, branch = "main"): GitStatus => ({ git: true, branch, uncommitted_count: count });
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
type Props = { state: ViewState | null; projectId?: string | null; shellsBusy?: boolean };
const open = (props: Props) => renderHook(
  ({ state, projectId = "p", shellsBusy = false }: Props) => useGitStatus({ state, projectId, shellsBusy }),
  { initialProps: props },
);

beforeEach(() => {
  setLocale("en");
  vi.useFakeTimers();
  vi.spyOn(api, "sessionGit").mockResolvedValue(status(1));
  vi.spyOn(api, "workspaceGit").mockResolvedValue(status(7));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

it("reads once for a burst of events, and again when more arrive during the read", async () => {
  const { result, rerender } = open({ state: view() });
  await pass(0);
  expect(result.current.uncommitted).toBe(1);
  expect(api.sessionGit).toHaveBeenCalledTimes(1);

  let answer: (value: GitStatus) => void = () => undefined;
  vi.mocked(api.sessionGit).mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }))
    .mockResolvedValue(status(5));
  for (let seq = 1; seq <= 20; seq += 1) rerender({ state: view({ files_revision: seq }) });
  await pass(SETTLE_MS);
  expect(api.sessionGit).toHaveBeenCalledTimes(2);
  for (let seq = 21; seq <= 40; seq += 1) rerender({ state: view({ files_revision: seq }) });
  await pass(10);
  expect(api.sessionGit).toHaveBeenCalledTimes(2); // never two at once
  answer(status(4));
  await pass(0);
  expect(result.current.uncommitted).toBe(4);
  await pass(SETTLE_MS * 2);
  expect(result.current.uncommitted).toBe(5);
  await pass(60_000);
  expect(api.sessionGit).toHaveBeenCalledTimes(3);
});

it("reads after a turn, a terminal command and a reconnect end, and when the window is back", async () => {
  const { rerender } = open({ state: view() });
  await pass(0);
  const count = () => vi.mocked(api.sessionGit).mock.calls.length;
  const steps: Array<[Props, Props]> = [
    [{ state: view({}, { execution: "running" }) }, { state: view() }],
    [{ state: view(), shellsBusy: true }, { state: view() }],
    [{ state: view({ connection: "reconnecting" }) }, { state: view() }],
  ];
  for (const [during, after] of steps) {
    const before = count();
    rerender(during);
    await pass(SETTLE_MS * 2);
    expect(count()).toBe(before);
    rerender(after);
    await pass(SETTLE_MS * 2);
    expect(count()).toBe(before + 1);
  }
  const before = count();
  window.dispatchEvent(new Event("focus"));
  document.dispatchEvent(new Event("visibilitychange"));
  await pass(SETTLE_MS * 2);
  expect(count()).toBe(before + 1);
});

it("keeps the last number through one failure, then shows it as unknown rather than 0", async () => {
  const { result, rerender } = open({ state: view() });
  await pass(0);
  vi.mocked(api.sessionGit).mockResolvedValueOnce(status(null)).mockRejectedValue(new Error("timeout"));
  rerender({ state: view({ files_revision: 1 }) });
  await pass(SETTLE_MS);
  expect(result.current.uncommitted).toBe(1);
  await pass(RETRY_MS);
  expect(result.current.uncommitted).toBeNull();
  expect(result.current.branch).toBe("main");
  await pass(120_000);
  expect(api.sessionGit).toHaveBeenCalledTimes(3); // it does not keep asking on its own
});

it("shows each session's and project's own directory, and drops a late answer for another one", async () => {
  let answer: (value: GitStatus) => void = () => undefined;
  vi.mocked(api.sessionGit).mockImplementation((id) => id === "a"
    ? new Promise((resolve) => { answer = resolve; }) : Promise.resolve(status(2, `wright/${id}`)));
  const { result, rerender } = open({ state: view() });
  rerender({ state: view({}, { session_id: "b", active: false, project_id: "q" }) });
  await pass(0);
  expect(api.sessionGit).toHaveBeenLastCalledWith("b", "q");
  expect(result.current).toMatchObject({ branch: "wright/b", uncommitted: 2 });
  answer(status(9));
  await pass(0);
  expect(result.current.uncommitted).toBe(2);
  rerender({ state: null, projectId: "other" });
  await pass(0);
  expect(api.workspaceGit).toHaveBeenLastCalledWith("other");
  expect(result.current.uncommitted).toBe(7);
});

it("knows the project's directory once, so a session seen before never shows the branch from before a switch", async () => {
  const local = (id: string) => ({
    state: view({}, { session_id: id, project_id: "p", environment: "local", execution_root: "/p", project_root: "/p" }) });
  const { result, rerender } = open(local("a"));
  await pass(0);
  rerender(local("b"));
  await pass(0);
  vi.mocked(api.sessionGit).mockResolvedValue(status(3, "feat/new"));
  act(() => result.current.refreshNow());
  await pass(0);
  expect(result.current.branch).toBe("feat/new");
  vi.mocked(api.sessionGit).mockReturnValue(new Promise(() => undefined));
  rerender(local("a"));
  expect(result.current).toMatchObject({ branch: "feat/new", uncommitted: 3 });
  rerender({ state: null });
  expect(result.current.branch).toBe("feat/new");
  rerender({ state: view({}, { session_id: "w", project_id: "p", environment: "worktree", branch_name: "wright/w" }) });
  expect(result.current).toMatchObject({ branch: "wright/w", uncommitted: null });
});

it("marks only events that may change files", () => {
  const event = (seq: number, type: string, payload = {}) => ({
    version: 2, stream_id: "s", session_id: "a", event_id: `e${seq}`, seq, type, payload, occurred_at: "",
  }) as unknown as Parameters<typeof applyEvent>[1];
  let state = applyEvent(view(), event(1, "tool.finished", { call_id: "r", name: "read", ok: true }));
  expect(state.files_revision).toBeUndefined();
  state = applyEvent(state, event(2, "tool.finished", { call_id: "w", name: "write", ok: true }));
  expect(state.files_revision).toBe(2);
  state = applyEvent(state, event(3, "content.delta", { content: "x" }));
  expect(state.files_revision).toBe(2);
  state = applyEvent(state, event(4, "tool.finished", { call_id: "c", name: "edit", agent_task_id: "t", agent_depth: 1 }));
  expect(state.files_revision).toBe(4);
});

it("shows no number for an unknown count or a clean directory", () => {
  const chip = (uncommitted: number | null) => <SessionBranch session={undefined} projectId="p" repo={false}
    git={{ branch: "main", uncommitted, refreshNow: vi.fn() }} move={vi.fn()} onError={vi.fn()} />;
  const { rerender } = render(chip(null));
  expect(screen.queryByText(/uncommitted/)).toBeNull();
  rerender(chip(0));
  expect(screen.queryByText(/uncommitted/)).toBeNull();
  rerender(chip(3));
  expect(screen.getByText("3 uncommitted").title).toContain("whoever made them");
});
