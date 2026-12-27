import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { BranchChip } from "../components/session/ConversationHeader";
import { DialogHost } from "../components/ui/dialogs";
import { setLocale } from "../i18n";
import type { SessionSummary } from "../types";
import { useMoveSession, type MoveSession } from "./useMoveSession";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function Chip({ session, uncommitted = 2, move = vi.fn(), git = true }: {
  session: Partial<SessionSummary>; uncommitted?: number; move?: MoveSession; git?: boolean;
}) {
  const menu = useMoveSession({ session: { session_id: "s", ...session } as SessionSummary, git, uncommitted, move });
  return <><BranchChip branch="main" uncommitted={uncommitted} menu={menu} /><DialogHost /></>;
}
const openMenu = () => fireEvent.click(screen.getByRole("button", { name: /^Branch main/ }));

it("moves to a worktree, with the uncommitted changes unless they are to stay", async () => {
  const move = vi.fn().mockResolvedValue(undefined);
  render(<Chip session={{ environment: "local" }} move={move} />);
  openMenu();
  fireEvent.click(screen.getByRole("menuitem", { name: /Move to an isolated worktree/ }));
  fireEvent.click(await screen.findByRole("checkbox", { name: "Take the uncommitted changes along" }));
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await waitFor(() => expect(move.mock.calls).toEqual([["s", "worktree", false]]));
});

it("moves back with everything", async () => {
  const move = vi.fn().mockResolvedValue(undefined);
  render(<Chip session={{ environment: "worktree", branch_name: "wright/s" }} move={move} />);
  openMenu();
  fireEvent.click(screen.getByRole("menuitem", { name: /Move to this checkout/ }));
  expect(await screen.findByText(/switches to wright\/s/)).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await waitFor(() => expect(move.mock.calls).toEqual([["s", "local", true]]));
});

it("waits for a session that works, and offers nothing outside Git", () => {
  const { rerender } = render(<Chip session={{ execution: "running" }} />);
  openMenu();
  expect((screen.getByRole("menuitem") as HTMLButtonElement).disabled).toBe(true);
  rerender(<Chip session={{}} git={false} />);
  expect(screen.queryByRole("button", { name: /^Branch main/ })).toBeNull();
});
