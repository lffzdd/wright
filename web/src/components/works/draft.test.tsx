import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { useWorks } from "../../app/useWorks";
import type { Work, WorkDraft } from "../../types";
import { DraftNotes } from "./DraftNotes";
import { WorkSchedules } from "./WorkSchedules";
import { InstructionsBrick } from "./WorkCard";

const empty: Work = {
  id: "work-1", name: "Untitled", description: "", icon: "cube", color: "gray", instructions: "Answer letters", instruction_tokens: 3,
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
  let kept = work;
  vi.spyOn(api, "works").mockResolvedValue({ works: [work] });
  vi.spyOn(api, "saveWork").mockImplementation(async (_, values) => { kept = { ...kept, ...values }; return kept; });
  const onError = vi.fn();
  const { result } = renderHook(() => useWorks(true, onError));
  await waitFor(() => expect(result.current.works).toHaveLength(2));
  return { result, onError };
}

it("puts a work together from a sentence, says why, and goes back to the sentence", async () => {
  const { result } = await open(empty);
  vi.spyOn(api, "draftWork").mockResolvedValue(draft);
  await act(() => result.current.drafts.make(empty, "Answer letters", null));
  const made = result.current.find("work-1") as Work;
  expect(made).toMatchObject({ name: "Letters", instructions: "You answer letters.", blocks: ["read"] });

  const openSection = vi.fn();
  render(<DraftNotes work={made} drafts={result.current.drafts} openSection={openSection} />);
  for (const said of ["The rules are in files", "For a poster", "every Monday", "Which tone?"]) screen.getByText(said);
  fireEvent.click(screen.getByRole("button", { name: "Set up" }));
  expect(openSection).toHaveBeenCalledWith("models");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Say it differently" })); });
  expect(result.current.find("work-1")).toMatchObject({ name: "Untitled", instructions: "Answer letters", blocks: [] });
  expect(result.current.drafts.of("work-1")).toBeUndefined();
});

it("keeps the name the user gave, and leaves the work alone when the model fails", async () => {
  const named = { ...empty, name: "Post" };
  const { result, onError } = await open(named);
  vi.spyOn(api, "draftWork").mockResolvedValueOnce(draft).mockRejectedValueOnce(new Error("quota"));
  await act(() => result.current.drafts.make(named, "Answer letters", null));
  expect(result.current.find("work-1")?.name).toBe("Post");
  await act(() => result.current.drafts.undo("work-1"));
  await act(() => result.current.drafts.make(named, "Answer letters", null));
  expect(onError).toHaveBeenCalledOnce();
  expect(result.current.find("work-1")?.blocks).toEqual([]);
  expect(result.current.drafts.busy("work-1")).toBe(false);
});

it("does not offer to go back once the user has changed the instructions", async () => {
  const { result } = await open(empty);
  vi.spyOn(api, "draftWork").mockResolvedValue(draft);
  await act(() => result.current.drafts.make(empty, "Answer letters", null));
  render(<DraftNotes work={{ ...empty, instructions: "Mine", blocks: [] }} drafts={result.current.drafts} openSection={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Say it differently" })).toBeNull();
  expect(screen.queryByText("The rules are in files")).toBeNull();
});

it("offers a draft only where there is a sentence and nothing to lose", () => {
  const onDraft = vi.fn();
  const { rerender } = render(<InstructionsBrick work={{ ...empty, instructions: "" }} save={vi.fn()} drafting={false}
    onDraft={onDraft} />);
  expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: " Letters " } });
  fireEvent.click(screen.getByRole("button"));
  expect(onDraft).toHaveBeenCalledWith("Letters");
  rerender(<InstructionsBrick work={empty} save={vi.fn()} drafting={false} />);
  expect(screen.queryByRole("button")).toBeNull();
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
