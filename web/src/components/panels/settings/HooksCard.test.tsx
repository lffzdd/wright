import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import { setLocale } from "../../../i18n";
import type { HookRun, HooksView } from "../../../types";
import { HooksCard } from "./HooksCard";
import { useHooks } from "./resources";

const guard = { event: "pre_tool_use", name: "guard", matcher: "shell", command: ["python3", "guard.py"], timeout: 5 };
const file = (patch: Partial<HooksView> = {}): HooksView => ({
  path: "/home/me/hooks.json", error: null, hooks: [guard], open_sessions: 0, outdated_sessions: 0, ...patch,
});
const run = (id: string, patch: Partial<HookRun> = {}): HookRun => ({
  id, time: Date.now() / 1000 - 120, event: "agent_stop", hook: `hook-${id}`, result: "allowed", duration_ms: 42, detail: "",
  ...patch,
});
function Card({ path = "/home/me/hooks.json" }: { path?: string }) {
  return <HooksCard hooks={useHooks("p", path, async (work) => work())} />;
}

beforeEach(() => {
  setLocale("en");
  vi.spyOn(api, "hooks").mockResolvedValue(file());
  vi.spyOn(api, "projectHooks").mockResolvedValue({ status: "none", files: [], hooks: [], problems: [] });
  vi.spyOn(api, "hookRuns").mockResolvedValue({ runs: [] });
  vi.spyOn(api, "openHooksFile").mockResolvedValue({ opened: "file" });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("says what is in effect, and opens the file without naming a path", async () => {
  render(<Card />);
  expect(await screen.findByText("1 hook in this file")).toBeTruthy();
  expect(screen.getByText(/Edits do not reach open sessions/)).toBeTruthy();
  expect(screen.getByText("No hook has run in this project yet.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open the hooks file in your editor" }));
  expect(api.openHooksFile).toHaveBeenCalledWith();
  vi.mocked(api.openHooksFile).mockRejectedValue(new Error("no desktop"));
  fireEvent.click(screen.getByRole("button", { name: "Open the hooks file in your editor" }));
  expect((await screen.findByRole("alert")).textContent).toBe("no desktop");
});

it("checks the file again on request: the mistake in the page's language, then the open sessions left behind", async () => {
  render(<Card />);
  const check = await screen.findByRole("button", { name: "Reload and check" });
  vi.mocked(api.hooks).mockResolvedValue(file({
    hooks: [], error: "unknown hook event: on_save", code: "error.hooks_event",
    params: { path: "/home/me/hooks.json", event: "on_save" },
  }));
  fireEvent.click(check);
  expect((await screen.findByRole("alert")).textContent).toContain("names an event that does not exist: on_save");
  expect(screen.getByText(/New sessions can't start until this is fixed/)).toBeTruthy();
  expect(screen.queryByText("guard")).toBeNull();

  vi.mocked(api.hooks).mockResolvedValue(file({ open_sessions: 3, outdated_sessions: 2 }));
  fireEvent.click(screen.getByRole("button", { name: "Checked" }));
  expect(await screen.findByText(/2 open sessions still use hooks they loaded earlier/)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(api.hookRuns).toHaveBeenCalledTimes(3);

  vi.mocked(api.hooks).mockRejectedValue(new Error("offline"));
  fireEvent.click(screen.getByRole("button", { name: "Checked" }));
  expect((await screen.findByRole("alert")).textContent).toBe("offline");
});

it("lists recent runs with their outcome, a few at first", async () => {
  vi.mocked(api.hookRuns).mockResolvedValue({ runs: [
    run("1", { result: "failed_blocked", event: "pre_tool_use", detail: "hook timed out after 5.0s", duration_ms: 5003 }),
    run("2", { result: "denied", detail: "tests fail" }), run("3", { duration_ms: null }),
    ...["4", "5", "6", "7"].map((id) => run(id)),
  ] });
  render(<Card />);
  const first = (await screen.findByText("hook-1")).closest("li")!;
  for (const text of ["pre_tool_use", "Failed, call blocked", "5.0s · 2 min ago", "hook timed out after 5.0s"]) {
    expect(first.textContent).toContain(text);
  }
  expect(screen.getByText("hook-3").closest("li")!.textContent).not.toMatch(/ms|null/);
  expect(screen.queryByText("hook-6")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show all 7" }));
  expect(screen.getByText("hook-7")).toBeTruthy();
});

it("reads another file when the setting changes, and with none still names sessions that run hooks", async () => {
  const { rerender } = render(<Card />);
  await screen.findByText("guard");
  vi.mocked(api.hooks).mockResolvedValue(file({ path: "", hooks: [], open_sessions: 1, outdated_sessions: 1 }));
  await act(async () => { rerender(<Card path="" />); });
  await waitFor(() => expect(screen.getByText("No hooks file is set.")).toBeTruthy());
  expect(screen.getByText(/still using hooks they loaded earlier: 1/)).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
});

it("shows the hooks a repository brings along, what it cannot use, and takes the answer", async () => {
  const project = {
    status: "unasked" as const, files: [".claude/settings.json"],
    hooks: [{ event: "PreToolUse", matcher: "Bash", command: "./check.sh" }],
    problems: [{ file: ".wright/hooks.json", text: "not JSON" }],
  };
  vi.mocked(api.projectHooks).mockResolvedValue(project);
  const approve = vi.spyOn(api, "approveProjectHooks").mockResolvedValue({ ...project, status: "approved" });
  render(<Card />);
  expect(await screen.findByText("Not approved yet")).toBeTruthy();
  expect(screen.getByText("./check.sh")).toBeTruthy();
  expect(screen.getByText(".wright/hooks.json: not JSON")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Run them" }));
  expect(await screen.findByText("Running")).toBeTruthy();
  expect(approve).toHaveBeenCalledWith("p", true);
  expect(screen.queryByRole("button", { name: "Run them" })).toBeNull();
});
