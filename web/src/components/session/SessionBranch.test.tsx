import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { MoveSession } from "../../app/useMoveSession";
import { setLocale } from "../../i18n";
import type { BranchView, SessionSummary } from "../../types";
import { DialogHost } from "../ui/dialogs";
import { SessionBranch } from "./SessionBranch";

const branch = (name: string, extra: Partial<BranchView> = {}): BranchView => ({
  name, remote: false, current: false, used_at: null, elsewhere: "", ...extra,
});

beforeEach(() => {
  setLocale("en");
  vi.spyOn(api, "branches").mockResolvedValue({ branches: [
    branch("main", { current: true }), branch("feat/login"), branch("wright/other", { elsewhere: "/w/other" }),
    branch("held", { elsewhere: "/w/held" }), branch("origin/feat/login", { remote: true }), branch("origin/docs", { remote: true }),
  ] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function Chip({ session, uncommitted = 2, move = vi.fn(), git = true, onError = vi.fn() }: {
  session?: Partial<SessionSummary>; uncommitted?: number; move?: MoveSession; git?: boolean;
  onError?: (reason: unknown) => void;
}) {
  return <><SessionBranch session={session && { session_id: "s", ...session } as SessionSummary} projectId="p" repo={git}
    git={{ branch: "main", uncommitted, refreshNow: vi.fn() }} move={move} onError={onError} /><DialogHost /></>;
}
const openMenu = () => fireEvent.click(screen.getByRole("button", { name: /^Branch main/ }));
const item = (name: string | RegExp) => screen.findByRole("menuitemradio", { name });

it("moves to a worktree, with the uncommitted changes unless they are to stay", async () => {
  const move = vi.fn().mockResolvedValue(undefined);
  render(<Chip session={{ environment: "local" }} move={move} />);
  openMenu();
  fireEvent.click(screen.getByRole("menuitem", { name: /Go on in a directory of its own/ }));
  fireEvent.click(await screen.findByRole("checkbox", { name: "Take the uncommitted changes along" }));
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await waitFor(() => expect(move.mock.calls).toEqual([["s", "worktree", false]]));
});

it("moves back with everything", async () => {
  const move = vi.fn().mockResolvedValue(undefined);
  render(<Chip session={{ environment: "worktree", branch_name: "wright/s" }} move={move} />);
  openMenu();
  fireEvent.click(screen.getByRole("menuitem", { name: /Move back to the project directory/ }));
  expect(await screen.findByText(/switches to wright\/s/)).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await waitFor(() => expect(move.mock.calls).toEqual([["s", "local", true]]));
});

it("waits for a session that works, and offers nothing outside Git", () => {
  const { rerender } = render(<Chip session={{ execution: "running" }} />);
  openMenu();
  expect(screen.getByText("Wait until the session is idle to switch")).toBeTruthy();
  for (const row of screen.getAllByRole("menuitem")) expect((row as HTMLButtonElement).disabled).toBe(true);
  rerender(<Chip session={{}} git={false} />);
  expect(screen.queryByRole("button", { name: /^Branch main/ })).toBeNull();
});

it("switches after saying what goes along, and offers what this directory can have", async () => {
  const change = vi.spyOn(api, "switchBranch").mockResolvedValue({ branch: "feat/login" });
  render(<Chip session={{}} />);
  openMenu();
  expect((await item("main")).getAttribute("aria-checked")).toBe("true");
  expect(screen.queryByText("wright/other")).toBeNull();
  expect(screen.queryByText("origin/feat/login")).toBeNull();
  expect(screen.getByText("origin/docs")).toBeTruthy();
  expect((await item(/^held/) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(await item("feat/login"));
  expect(await screen.findByText(/^2 files are not committed yet and go along/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Switch with changes" }));
  await waitFor(() => expect(change.mock.calls).toEqual([["p", "feat/login", false]]));
});

it("creates a branch from what was typed, without a session too", async () => {
  const refusal = new Error("There is a branch named fix already.");
  const change = vi.spyOn(api, "switchBranch").mockRejectedValue(refusal);
  const onError = vi.fn();
  render(<Chip uncommitted={0} onError={onError} />);
  openMenu();
  await item("main");
  expect(screen.queryByRole("menuitem", { name: /directory of its own/ })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "main" } });
  expect(screen.queryByRole("menuitem", { name: /^Create branch/ })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "fix" } });
  fireEvent.click(screen.getByRole("menuitem", { name: "Create branch fix" }));
  await waitFor(() => expect(onError).toHaveBeenCalledWith(refusal));
  expect(change.mock.calls).toEqual([["p", "fix", true]]);
});
