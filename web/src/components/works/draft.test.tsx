import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { useWorks } from "../../app/useWorks";
import type { Work, WorkDraft } from "../../types";
import { DraftNotes } from "./DraftNotes";
import { WorkSchedules } from "./WorkSchedules";
import { InstructionsDrawer } from "./InstructionsDrawer";
import { WishBox } from "./WorkCard";

const empty: Work = {
  id: "work-1", name: "Untitled preset", description: "", icon: "cube", color: "gray", instructions: "Answer letters", instruction_tokens: 3,
  model: "", effort: "", blocks: [], works: [], knowledge: [], servers: [], skills: [], mention_tokens: 5, starters: [], builtin: false, changed: false,
};
const draft: WorkDraft = {
  work: { name: "Letters", description: "Answers letters", icon: "mail", color: "green", instructions: "You answer letters.",
    blocks: ["read"], starters: [] },
  reasons: [{ id: "read", why: "The rules are in files", ready: true }, { id: "images", why: "For a poster", ready: false }],
  when: "every Monday", cron: "0 9 * * 1", questions: ["Which tone?"],
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); });

async function open(work: Work) {
  vi.spyOn(api, "works").mockResolvedValue({ works: [work] });
  const onError = vi.fn();
  const { result } = renderHook(() => useWorks(true, onError));
  await waitFor(() => expect(result.current.works).toHaveLength(2));
  act(() => result.current.editor.show(work.id));
  return { result, onError };
}

it("puts a work together from a sentence, says why, and goes back to the sentence", async () => {
  const { result } = await open(empty);
  vi.spyOn(api, "draftWork").mockResolvedValue(draft);
  await act(() => result.current.drafts.make(empty, "Answer letters", null));
  const made = result.current.editor.work;
  expect(made).toMatchObject({ name: "Letters", instructions: "You answer letters.", blocks: ["read"] });

  const openSection = vi.fn();
  render(<DraftNotes work={made} drafts={result.current.drafts} openSection={openSection} onRefine={vi.fn()} />);
  for (const said of ["The rules are in files", "For a poster", "every Monday", "Which tone?"]) screen.getByText(said);
  fireEvent.click(screen.getByRole("button", { name: "Set up" }));
  expect(openSection).toHaveBeenCalledWith("models");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Say it differently" })); });
  expect(result.current.editor.work).toMatchObject({ name: "Untitled preset", instructions: "Answer letters", blocks: [] });
  expect(result.current.drafts.of("work-1")).toBeUndefined();
});

it("changes what it made by the answers to its questions, shows what changed, and takes it back", async () => {
  const { result } = await open(empty);
  const ask = vi.spyOn(api, "draftWork").mockResolvedValueOnce(draft).mockResolvedValueOnce({
    ...draft, work: { ...draft.work, instructions: "You answer letters.\n- Be warm.", blocks: ["read", "web"] },
    reasons: [], when: "", cron: "", questions: [],
  });
  await act(() => result.current.drafts.make(empty, "Answer letters", null));
  const { drafts, editor } = result.current;
  const notes = () => <DraftNotes work={result.current.editor.work} drafts={result.current.drafts} openSection={vi.fn()}
    onRefine={(wish) => drafts.refine(editor.work, wish, "p")} />;
  const { rerender } = render(notes());
  fireEvent.change(screen.getByRole("textbox", { name: "Which tone?" }), { target: { value: "Warm" } });
  fireEvent.change(screen.getByRole("textbox", { name: "Have it changed" }), { target: { value: "Look things up" } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Change it" })); });
  expect(ask).toHaveBeenLastCalledWith("Which tone?\n→ Warm\n\nLook things up", "p", expect.objectContaining({
    instructions: "You answer letters.", blocks: ["read"] }));
  rerender(notes());
  expect(result.current.editor.work.blocks).toEqual(["read", "web"]);
  expect(screen.getByText("+Web and search")).toBeTruthy();
  expect(document.querySelector(".rule-lines .add")?.textContent).toContain("Be warm.");
  screen.getByText("every Monday");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Take it back" })); });
  rerender(notes());
  expect(result.current.editor.work).toMatchObject({ instructions: "You answer letters.", blocks: ["read"] });
  screen.getByRole("textbox", { name: "Which tone?" });
});

it("keeps the name the user gave, and leaves the work alone when the model fails", async () => {
  const named = { ...empty, name: "Post" };
  const { result, onError } = await open(named);
  vi.spyOn(api, "draftWork").mockResolvedValueOnce(draft).mockRejectedValueOnce(new Error("quota"));
  await act(() => result.current.drafts.make(named, "Answer letters", null));
  expect(result.current.editor.work.name).toBe("Post");
  act(() => result.current.drafts.undo("work-1"));
  await act(() => result.current.drafts.make(named, "Answer letters", null));
  expect(onError).toHaveBeenCalledOnce();
  expect(result.current.editor.work.blocks).toEqual([]);
  expect(result.current.drafts.busy("work-1")).toBe(false);
});

it("does not offer to go back once the user has changed the instructions", async () => {
  const { result } = await open(empty);
  vi.spyOn(api, "draftWork").mockResolvedValue(draft);
  await act(() => result.current.drafts.make(empty, "Answer letters", null));
  render(<DraftNotes work={{ ...empty, instructions: "Mine", blocks: [] }} drafts={result.current.drafts} openSection={vi.fn()}
    onRefine={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Say it differently" })).toBeNull();
  expect(screen.queryByText("The rules are in files")).toBeNull();
});

it("offers a draft only where there is a sentence", () => {
  const onDraft = vi.fn();
  render(<WishBox work={{ ...empty, instructions: "" }} save={vi.fn()} drafting={false}
    onDraft={onDraft} />);
  expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: " Letters " } });
  fireEvent.click(screen.getByRole("button"));
  expect(onDraft).toHaveBeenCalledWith("Letters");
});

it("begins the first schedule with what the draft says", async () => {
  vi.spyOn(api, "projectSchedules").mockResolvedValue([]);
  const create = vi.spyOn(api, "createSchedule").mockResolvedValue({});
  render(<WorkSchedules work={{ ...empty, name: "Letters" }} projectId="p" openSession={vi.fn()} onError={vi.fn()}
    adding={{ name: "Letters", prompt: "Answer the mail", trigger: { type: "cron", cron: "0 9 * * 1" } }} />);
  fireEvent.click(await screen.findByRole("button", { name: "Create schedule" }));
  await waitFor(() => expect(create).toHaveBeenCalledWith("p", expect.objectContaining({
    name: "Letters", prompt: "Answer the mail", trigger: { type: "cron", cron: "0 9 * * 1" }, work: "work-1",
  })));
});

it("writes the instructions in their drawer, and offers the text they came with only while they differ from it", () => {
  const save = vi.fn();
  const ready = { ...empty, builtin: true, instructions: "Run the tests.", ready_instructions: "Run the tests.\n" };
  const { rerender } = render(<InstructionsDrawer choice={null} work={ready} save={save} onClose={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Back to the original" })).toBeNull();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Rhyme." } });
  expect(save).toHaveBeenLastCalledWith({ instructions: "Rhyme." });
  rerender(<InstructionsDrawer choice={null} work={{ ...ready, instructions: "Rhyme." }} save={save} onClose={vi.fn()} />);
  fireEvent.blur(screen.getByRole("textbox"));
  fireEvent.click(screen.getByRole("button", { name: "Back to the original" }));
  expect(save).toHaveBeenLastCalledWith({ instructions: ready.ready_instructions });
});
