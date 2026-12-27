import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { SkillFileRow, SkillFileView } from "../../types";
import * as dialogs from "../ui/dialogs";
import { SkillsPage } from "./SkillsPage";

const row = (id: string, scope: SkillFileRow["scope"], more: Partial<SkillFileRow> = {}): SkillFileRow => ({
  id, scope, description: `About ${id}`, enabled: true, shadowed: false, error: "", ...more,
});
const file = (id: string, scope: SkillFileRow["scope"], more: Partial<SkillFileView> = {}): SkillFileView => ({
  id, scope, text: "old text", revision: "r1", path: `/skills/${id}/SKILL.md`, files: [], file_count: 0, ...more,
});

beforeEach(() => {
  vi.spyOn(api, "skillFiles").mockResolvedValue({ errors: [], skills: [
    row("notes", "project"), row("notes", "user", { shadowed: true }),
    row("broken", "user", { error: "name must match" }), row("commit", "builtin"),
  ] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("switches a skill where it is listed, but not one that is not used", async () => {
  const set = vi.spyOn(api, "setSkillSwitch").mockResolvedValue({
    errors: [], locked: false, skills: [{ id: "notes", name: "notes", description: "", enabled: false }],
  });
  render(<SkillsPage projectId="ws" />);
  expect(await screen.findAllByRole("switch")).toHaveLength(2);
  fireEvent.click(screen.getByRole("switch", { name: "Turn notes on or off" }));
  await waitFor(() => expect(screen.getByRole("switch", { name: /notes/ }).getAttribute("aria-checked")).toBe("false"));
  expect(set).toHaveBeenCalledWith("ws", "notes", false);
});

it("edits the file of a skill, also of one that does not load", async () => {
  vi.spyOn(api, "skillFile").mockResolvedValue(file("broken", "user", { files: ["a.md"], file_count: 1 }));
  const save = vi.spyOn(api, "saveSkillFile").mockResolvedValue(file("broken", "user", { text: "new text", revision: "r2" }));
  render(<SkillsPage projectId="ws" />);
  fireEvent.click(await screen.findByRole("button", { name: "broken" }));
  const text = await screen.findByRole("textbox") as HTMLTextAreaElement;
  expect(screen.getByText(/a\.md/)).toBeTruthy();
  fireEvent.change(text, { target: { value: "new text" } });
  fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Back" })).toBeTruthy());
  expect(save).toHaveBeenCalledWith("ws", "broken", { scope: "user", text: "new text", expected_revision: "r1" });
});

it("keeps the text when saving fails, and asks before it is thrown away", async () => {
  vi.spyOn(api, "skillFile").mockResolvedValue(file("notes", "project"));
  vi.spyOn(api, "saveSkillFile").mockRejectedValue(new Error("the skill changed on disk; open it again"));
  const confirm = vi.spyOn(dialogs, "confirmDialog").mockResolvedValue(false);
  render(<SkillsPage projectId="ws" />);
  fireEvent.click((await screen.findAllByRole("button", { name: "notes" }))[0]);
  fireEvent.change(await screen.findByRole("textbox"), { target: { value: "mine" } });
  fireEvent.click(screen.getByRole("button", { name: "Save skill" }));
  expect((await screen.findByRole("alert")).textContent).toContain("changed on disk");
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(confirm).toHaveBeenCalled());
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("mine");
});

it("copies a built-in skill to change it", async () => {
  vi.spyOn(api, "skillFile").mockResolvedValue(file("commit", "builtin"));
  const save = vi.spyOn(api, "saveSkillFile").mockResolvedValue(file("commit", "user"));
  render(<SkillsPage projectId="ws" />);
  fireEvent.click(await screen.findByRole("button", { name: "commit" }));
  expect((await screen.findByRole("textbox") as HTMLTextAreaElement).readOnly).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Copy and customize" }));
  await waitFor(() => expect((screen.getByRole("textbox") as HTMLTextAreaElement).readOnly).toBe(false));
  expect(save).toHaveBeenCalledWith("ws", "commit", { scope: "user", text: "old text", expected_revision: undefined });
});

it("clears the loading notice when no project is selected", () => {
  render(<SkillsPage projectId={null} />);
  expect(screen.getByText("No project is selected.")).toBeTruthy();
  expect(screen.queryByText("Loading…")).toBeNull();
});
