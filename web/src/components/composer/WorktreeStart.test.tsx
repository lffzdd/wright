import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import type { WorktreeSetupView } from "../../types";
import { emptyDraft } from "./draft";
import { EnvironmentChoice } from "./EnvironmentChoice";
import { useWorktreeSetup } from "./useWorktreeSetup";
import { WorktreeSetupApproval } from "./WorktreeStart";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const branch = (name: string, current = false) => ({ name, current, remote: false, used_at: null, elsewhere: "" });
const setupOf = (patch: Partial<WorktreeSetupView> = {}): WorktreeSetupView => ({
  status: "none", file: "", commands: [], problem: "", patterns: [], files: [], files_total: 0,
  branches: [branch("main", true), branch("release")], ...patch,
});

function New() {
  const [draft, setDraft] = useState({ ...emptyDraft(), environment: "worktree" as "local" | "worktree" | undefined });
  const setup = useWorktreeSetup("p", draft.environment === "worktree");
  return <>
    <EnvironmentChoice sessionId="new" draft={draft} git setup={setup}
      updateDraft={(_, patch) => setDraft((current) => ({ ...current, ...patch(current) }))} />
    <WorktreeSetupApproval setup={setup} />
    <output>{draft.branch ?? ""}</output>
  </>;
}

it("starts from the current branch until another is chosen", async () => {
  vi.spyOn(api, "worktreeSetup").mockResolvedValue(setupOf());
  render(<New />);
  const pill = await screen.findByRole("button", { name: "Branch the worktree starts from" });
  expect(pill.textContent).toContain("From main");
  fireEvent.click(pill);
  expect(screen.queryByRole("searchbox")).toBeNull();
  fireEvent.click(screen.getByRole("menuitemradio", { name: /release/ }));
  expect(pill.textContent).toContain("From release");
  expect(screen.getByRole("status").textContent).toBe("release");
  fireEvent.click(pill);
  fireEvent.click(screen.getByRole("menuitemradio", { name: /main/ }));
  expect(screen.getByRole("status").textContent).toBe("");
});

it("finds one of many branches by name", async () => {
  const many = Array.from({ length: 12 }, (_, index) => branch(`topic-${index}`));
  vi.spyOn(api, "worktreeSetup").mockResolvedValue(setupOf({ branches: [branch("main", true), ...many] }));
  render(<New />);
  fireEvent.click(await screen.findByRole("button", { name: "Branch the worktree starts from" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "Find a branch" }), { target: { value: "TOPIC-11" } });
  expect(screen.getAllByRole("menuitemradio").map((item) => item.textContent)).toEqual(["topic-11"]);
});

it("saves files and commands line by line and shows what they come to", async () => {
  vi.spyOn(api, "worktreeSetup").mockResolvedValue(setupOf());
  const save = vi.spyOn(api, "saveWorktreeSetup").mockResolvedValue(
    setupOf({ status: "approved", commands: ["npm ci", "npm run db"], files: [".env"], files_total: 1 }));
  render(<New />);
  const open = await screen.findByRole("button", { name: "Set up" });
  fireEvent.click(open);
  const dialog = within(screen.getByRole("dialog"));
  fireEvent.change(dialog.getByRole("textbox", { name: /Copy these files/ }), { target: { value: " .env* \n\n" } });
  fireEvent.change(dialog.getByRole("textbox", { name: /run these commands/ }), { target: { value: "npm ci\nnpm run db" } });
  fireEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(save.mock.calls).toEqual([["p", ["npm ci", "npm run db"], [".env*"]]]);
  expect(open.textContent).toBe("Files copied: 1 · Setup commands: 2");
});

it("keeps the dialog open with the reason when saving fails", async () => {
  vi.spyOn(api, "worktreeSetup").mockResolvedValue(setupOf());
  vi.spyOn(api, "saveWorktreeSetup").mockRejectedValue(new Error("disk full"));
  render(<New />);
  fireEvent.click(await screen.findByRole("button", { name: "Set up" }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect((await screen.findByRole("alert")).textContent).toBe("disk full");
});

it("asks about commands of the repository, and only for a worktree", async () => {
  const read = vi.spyOn(api, "worktreeSetup").mockResolvedValue(setupOf({ status: "unasked", commands: ["make ready"] }));
  const trust = vi.spyOn(api, "trustWorktreeSetup").mockResolvedValue(setupOf({ status: "approved", commands: ["make ready"] }));
  render(<New />);
  expect(await screen.findByText("make ready")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Run them" }));
  await waitFor(() => expect(screen.queryByText("make ready")).toBeNull());
  expect(trust.mock.calls).toEqual([["p", true]]);
  fireEvent.click(screen.getByRole("button", { name: "Where the session works" }));
  fireEvent.click(screen.getByRole("menuitemradio", { name: /This checkout/ }));
  expect(screen.queryByRole("button", { name: "Branch the worktree starts from" })).toBeNull();
  expect(read).toHaveBeenCalledTimes(1);
});
