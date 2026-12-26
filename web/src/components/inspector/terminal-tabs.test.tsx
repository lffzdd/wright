import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { RequestedTab } from "../../app/useFocusRequests";
import { shownPanel } from "../../testing/inspectorPanel";
import type { UserTerminal, ViewState } from "../../types";
import { Inspector } from "./Inspector";

vi.mock("../terminal/ShellView", () => ({
  ShellView: ({ shell, active, input }: { shell: UserTerminal; active: boolean; input?: { text: string } | null }) => (
    <div data-testid={shell.terminal_id} hidden={!active}>{input?.text ?? ""}</div>),
}));

const state = {
  session: { session_id: "s", active: true, status: "idle", execution_root: "/p" }, plan: {}, pending_interactions: [],
  usage: {}, connection: "connected",
  timeline: [{ id: "t", kind: "shell", name: "shell", call_id: "c", phase: "succeeded",
    arguments: { command: "npm test" }, result: { data: { exit_code: 0 } }, output: "ok" }],
} as unknown as ViewState;
const shell = (id: string, busy = false): UserTerminal => ({
  terminal_id: id, title: `zsh ${id}`, shell: "zsh", cwd: "/p", created_at: 1, running: true, busy, exit_code: null,
});
const onMoveOut = vi.fn();
const onTerminal = vi.fn();
const panel = (tab?: RequestedTab, request = 1, here = true) => <Inspector state={state} sessionId="s" open
  close={() => undefined} tabRequest={tab && { tab, request }}
  terminal={here ? { projectId: "p", onMoveOut } : null} onTerminal={onTerminal} />;
const tabNames = () => [...document.querySelectorAll(".panel-tab-label")].map((item) => item.textContent);

beforeEach(() => {
  vi.spyOn(api, "changes").mockResolvedValue({ changes: [], baseline: "HEAD", local_warning: false });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); });
const have = (...shells: UserTerminal[]) => vi.spyOn(api, "terminals")
  .mockResolvedValue({ available: true, reason: null, terminals: shells });

it("gives each of the project's shells a tab, and closing one ends it", async () => {
  have(shell("1"), shell("2"));
  const end = vi.spyOn(api, "closeTerminal").mockResolvedValue({ closed: true });
  render(panel());
  await waitFor(() => expect(tabNames()).toEqual(["Overview", "zsh 1", "zsh 2"]));
  expect(shownPanel()).toBe("Overview");
  fireEvent.click(screen.getByRole("button", { name: "Close zsh 1" }));
  await waitFor(() => expect(tabNames()).toEqual(["Overview", "zsh 2"]));
  expect(end).toHaveBeenCalledWith("1");
});

it("asks before it ends a shell that is at work", async () => {
  have(shell("1", true));
  const end = vi.spyOn(api, "closeTerminal");
  render(panel());
  fireEvent.click(await screen.findByRole("button", { name: "Close zsh 1" }));
  await act(async () => { await Promise.resolve(); });
  expect(end).not.toHaveBeenCalled();
  expect(tabNames()).toContain("zsh 1");
});

it("opens a shell when the terminal is asked for and there is none, then goes back to what was shown", async () => {
  have();
  const open = vi.spyOn(api, "openTerminal").mockResolvedValue(shell("9"));
  const { rerender } = render(panel("terminal"));
  await waitFor(() => expect(shownPanel()).toBe("zsh 9"));
  expect(open).toHaveBeenCalledTimes(1);
  expect(screen.getByTestId("9").hidden).toBe(false);
  rerender(panel("leave-terminal", 2));
  expect(shownPanel()).toBe("Overview");
  rerender(panel("terminal", 3));
  await waitFor(() => expect(shownPanel()).toBe("zsh 9"));
  expect(open).toHaveBeenCalledTimes(1);
});

it("types a command the agent ran into the last shell", async () => {
  have(shell("1"));
  render(panel("agent"));
  fireEvent.click(await screen.findByRole("button", { name: "Run in a shell" }));
  await waitFor(() => expect(shownPanel()).toBe("zsh 1"));
  expect(screen.getByTestId("1").textContent).toBe("npm test\r");
});

it("explains why there are no shells instead of opening one", async () => {
  vi.spyOn(api, "terminals").mockResolvedValue({ available: false, reason: "Needs macOS or Linux.", terminals: [] });
  render(panel("terminal"));
  expect(await screen.findByText(/Needs macOS or Linux/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open in a tab" }));
  expect(screen.queryByRole("menuitem", { name: /Terminal/ })).toBeNull();
});

it("takes its tabs away when the terminal moves under the conversation", async () => {
  have(shell("1"));
  const { rerender } = render(panel("terminal"));
  await waitFor(() => expect(shownPanel()).toBe("zsh 1"));
  fireEvent.contextMenu(screen.getByRole("tab", { name: "zsh 1" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Move under the conversation" }));
  expect(onMoveOut).toHaveBeenCalled();
  rerender(panel("terminal", 1, false));
  expect(tabNames()).toEqual(["Overview"]);
  // The plus still leads to it, where it is now.
  fireEvent.click(screen.getByRole("button", { name: "Open in a tab" }));
  fireEvent.click(screen.getByRole("menuitem", { name: /Terminal/ }));
  expect(onTerminal).toHaveBeenCalledTimes(1);
  expect(tabNames()).toEqual(["Overview"]);
});
