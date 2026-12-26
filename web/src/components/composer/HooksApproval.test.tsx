import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { ProjectHooksView, ViewState } from "../../types";
import { ProjectHooksApproval, SessionHooksApproval } from "./HooksApproval";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const hooks = (status: ProjectHooksView["status"]): ProjectHooksView => ({
  status, files: [".claude/settings.json"], problems: [],
  hooks: [{ event: "PreToolUse", matcher: "Bash", command: "./check.sh" }, { event: "Stop", matcher: "*", command: "date" }],
});
const state = (status: ProjectHooksView["status"]) =>
  ({ session: { session_id: "s" }, project_hooks: hooks(status) }) as unknown as ViewState;

it("shows every command and sends one answer for all of them", async () => {
  const trust = vi.spyOn(api, "trustProjectHooks").mockResolvedValue({ project_hooks: hooks("approved") });
  render(<SessionHooksApproval state={state("unasked")} />);
  expect(screen.getByText("PreToolUse (Bash): ./check.sh")).toBeTruthy();
  expect(screen.getByText("Stop: date")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Run them" }));
  await waitFor(() => expect(trust.mock.calls).toEqual([["s", true]]));
});

it.each(["none", "approved", "rejected"] as const)("asks nothing when the answer is %s", (status) => {
  const { container } = render(<SessionHooksApproval state={state(status)} />);
  expect(container.innerHTML).toBe("");
});

it("asks before the session exists, and is gone once answered", async () => {
  vi.spyOn(api, "projectHooks").mockResolvedValue(hooks("unasked"));
  const approve = vi.spyOn(api, "approveProjectHooks").mockResolvedValue(hooks("rejected"));
  render(<ProjectHooksApproval projectId="p" />);
  fireEvent.click(await screen.findByRole("button", { name: "Don't run" }));
  await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
  expect(approve.mock.calls).toEqual([["p", false]]);
});
